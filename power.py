"""Timer per allenamenti di powerlifting.

Uso: python power.py [scheda.csv]
"""

import csv
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

COLONNE = [
    "esercizio", "peso", "intensità", "serie", "ripetizioni", "recupero 1", "recupero 2",
]

COLORE_PRONTO = "#1f2937"  # grigio: pronto a iniziare
COLORE_SERIE = "#1d4ed8"  # blu: serie in corso
COLORE_RECUPERO_1 = "#991b1b"  # rosso: primo recupero non ancora scaduto
COLORE_RECUPERO_2 = "#b45309"  # arancio: primo scaduto, secondo in corso
COLORE_SCADUTO = "#15803d"  # verde: recupero terminato


# --- Dati -------------------------------------------------------------------


@dataclass
class Blocco:
    """Una riga della scheda."""

    peso: float
    intensita: float
    serie: int
    ripetizioni: int
    recuperi: list[int]  # secondi dalla fine della serie, in ordine crescente


@dataclass
class Esercizio:
    nome: str
    blocchi: list[Blocco]

    def blocco(self, serie_fatte: int) -> Blocco:
        """Blocco della prossima serie. L'ultimo si ripete senza limite."""
        for blocco in self.blocchi:
            if serie_fatte < blocco.serie:
                return blocco
            serie_fatte -= blocco.serie
        return self.blocchi[-1]


def leggi_numero(testo: str) -> float:
    return float(testo.replace(",", "."))


def leggi_tempo(testo: str) -> int:
    """'3:00' -> 180; accetta anche '0:90' -> 90."""
    minuti, secondi = testo.split(":")
    return int(minuti) * 60 + int(secondi)


def leggi_scheda(percorso: Path) -> list[Esercizio]:
    with open(percorso, newline="", encoding="utf-8-sig") as f:
        separatore = ";" if ";" in f.readline() else ","
        f.seek(0)
        righe = list(csv.reader(f, delimiter=separatore, skipinitialspace=True))

    intestazione = [c.strip().lower() for c in righe[0]] if righe else []
    mancanti = [c for c in COLONNE if c not in intestazione]
    if mancanti:
        raise ValueError(f"Colonne mancanti: {', '.join(mancanti)}")

    esercizi: list[Esercizio] = []
    for numero, valori in enumerate(righe[1:], start=2):
        if not any(v.strip() for v in valori):
            continue
        valori = [v.strip() for v in valori] + [""] * len(intestazione)
        riga = dict(zip(intestazione, valori))
        try:
            recuperi = [riga["recupero 1"], riga["recupero 2"]]
            blocco = Blocco(
                peso=leggi_numero(riga["peso"]),
                intensita=leggi_numero(riga["intensità"].rstrip("%")),
                serie=int(riga["serie"]),
                ripetizioni=int(riga["ripetizioni"]),
                recuperi=sorted(leggi_tempo(r) for r in recuperi if r),
            )
        except ValueError as errore:
            raise ValueError(f"Riga {numero} non valida: {errore}") from errore
        nome = riga["esercizio"]
        if not esercizi or esercizi[-1].nome != nome:
            esercizi.append(Esercizio(nome, []))
        esercizi[-1].blocchi.append(blocco)

    if not esercizi:
        raise ValueError("La scheda non contiene esercizi.")
    return esercizi


def salva_sessione(serie: list[dict], cartella: Path) -> Path:
    """Scrive le serie svolte in un nuovo CSV, senza sovrascrivere gli altri."""
    cartella.mkdir(parents=True, exist_ok=True)
    base = f"allenamento_{serie[0]['data']}"
    percorso = cartella / f"{base}.csv"
    n = 2
    while percorso.exists():
        percorso = cartella / f"{base}_{n}.csv"
        n += 1
    with open(percorso, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(serie[0]))
        writer.writeheader()
        writer.writerows(serie)
    return percorso


def formatta_tempo(secondi: int) -> str:
    return f"{secondi // 60}:{secondi % 60:02d}"


# --- Impostazioni -----------------------------------------------------------


@dataclass
class Impostazioni:
    """Cartelle scelte dall'utente, conservate tra un avvio e l'altro."""

    cartella_schede: Path | None = None
    cartella_sessioni: Path | None = None

    def complete(self) -> bool:
        cartelle = (self.cartella_schede, self.cartella_sessioni)
        return all(c is not None and c.is_dir() for c in cartelle)

    @staticmethod
    def _archivio() -> QSettings:
        return QSettings(
            QSettings.Format.IniFormat, QSettings.Scope.UserScope, "power", "power"
        )

    @classmethod
    def carica(cls) -> "Impostazioni":
        archivio = cls._archivio()
        schede = archivio.value("cartella_schede")
        sessioni = archivio.value("cartella_sessioni")
        return cls(
            Path(schede) if schede else None, Path(sessioni) if sessioni else None
        )

    def salva(self) -> bool:
        archivio = self._archivio()
        archivio.setValue("cartella_schede", str(self.cartella_schede))
        archivio.setValue("cartella_sessioni", str(self.cartella_sessioni))
        archivio.sync()
        return archivio.status() == QSettings.Status.NoError


# --- Interfaccia ------------------------------------------------------------


def scegli_scheda(cartella: Path, parent: QWidget | None = None) -> Path | None:
    """L'unica scheda della cartella; se non è una sola, la fa scegliere."""
    schede = list(cartella.glob("*.csv"))
    if len(schede) == 1:
        return schede[0]
    scelta, _ = QFileDialog.getOpenFileName(
        parent, "Apri scheda", str(cartella), "CSV (*.csv)"
    )
    return Path(scelta) if scelta else None


def apri_scheda(percorso: Path, parent: QWidget | None = None) -> list[Esercizio] | None:
    try:
        return leggi_scheda(percorso)
    except (OSError, ValueError) as errore:
        QMessageBox.critical(parent, "Scheda non valida", f"{percorso}\n\n{errore}")
        return None


class FinestraImpostazioni(QDialog):
    def __init__(self, impostazioni: Impostazioni, parent: QWidget | None = None):
        super().__init__(parent)
        self.impostazioni = impostazioni
        self.setWindowTitle("Impostazioni")
        self.setMinimumWidth(640)

        self.txt_schede = QLineEdit(str(impostazioni.cartella_schede or ""))
        self.txt_sessioni = QLineEdit(str(impostazioni.cartella_sessioni or ""))
        self.lbl_errore = QLabel()
        self.lbl_errore.setWordWrap(True)
        self.lbl_errore.setStyleSheet("color: #dc2626;")
        self.lbl_errore.hide()

        B = QDialogButtonBox.StandardButton
        pulsanti = QDialogButtonBox(B.Save | B.Cancel)
        pulsanti.button(B.Save).setText("Salva")
        pulsanti.button(B.Cancel).setText("Annulla")
        pulsanti.accepted.connect(self.accept)
        pulsanti.rejected.connect(self.reject)

        campi = QFormLayout()
        campi.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        campi.addRow("Cartella schede:", self._riga(self.txt_schede))
        campi.addRow("Cartella sessioni:", self._riga(self.txt_sessioni))
        layout = QVBoxLayout(self)
        layout.addLayout(campi)
        layout.addWidget(self.lbl_errore)
        layout.addWidget(pulsanti)

    def _riga(self, campo: QLineEdit) -> QHBoxLayout:
        sfoglia = QPushButton("Sfoglia…")
        sfoglia.setAutoDefault(False)
        sfoglia.clicked.connect(lambda: self._sfoglia(campo))
        riga = QHBoxLayout()
        riga.addWidget(campo, 1)
        riga.addWidget(sfoglia)
        return riga

    def _sfoglia(self, campo: QLineEdit) -> None:
        scelta = QFileDialog.getExistingDirectory(self, "Scegli cartella", campo.text())
        if scelta:
            campo.setText(scelta)

    def _errore(self, testo: str) -> None:
        self.lbl_errore.setText(testo)
        self.lbl_errore.show()

    def accept(self) -> None:
        testo_schede = self.txt_schede.text().strip()
        testo_sessioni = self.txt_sessioni.text().strip()
        for nome, testo in (("schede", testo_schede), ("sessioni", testo_sessioni)):
            if not testo:
                self._errore(f"Scegli la cartella {nome}.")
                return
            if not Path(testo).is_absolute():
                self._errore(f"La cartella {nome} deve essere un percorso assoluto.")
                return
        schede, sessioni = Path(testo_schede), Path(testo_sessioni)
        if not schede.is_dir():
            self._errore(f"La cartella schede non esiste: {schede}")
            return
        try:
            sessioni.mkdir(parents=True, exist_ok=True)
        except OSError as errore:
            self._errore(f"Cartella sessioni non utilizzabile: {errore}")
            return
        nuove = Impostazioni(schede, sessioni)
        if not nuove.salva():
            self._errore("Impossibile salvare le impostazioni.")
            return
        self.impostazioni = nuove
        super().accept()


class Finestra(QWidget):
    def __init__(self, impostazioni: Impostazioni, scheda: Path | None = None):
        super().__init__()
        self.impostazioni = impostazioni
        self.scheda = scheda  # se assente, si cerca nella cartella delle schede
        self.esercizi: list[Esercizio] = []
        self.indice = 0
        self.serie_fatte = 0  # nell'esercizio corrente
        self.registro: list[dict] = []
        self.stato = "iniziale"  # iniziale | pronto | serie | recupero | fine
        self.inizio = 0.0
        self.recuperi: list[int] = []
        self.salvato = False
        self.attivata = False

        self.setWindowTitle("Power")
        self.setObjectName("finestra")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.resize(820, 680)

        self.link_impostazioni = QLabel(
            '<a href="#" style="color: white;">Impostazioni</a>',
            alignment=Qt.AlignmentFlag.AlignRight,
        )
        self.link_impostazioni.setTextInteractionFlags(
            Qt.TextInteractionFlag.LinksAccessibleByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
        )
        self.link_impostazioni.linkActivated.connect(self.apri_impostazioni)
        self.lbl_esercizio = self._etichetta(38, True)
        self.lbl_kg = self._etichetta(120, True)
        self.lbl_dettagli = self._etichetta(26)
        self.lbl_stato = self._etichetta(24)
        self.lbl_timer = self._etichetta(96, True)
        self.btn_serie = QPushButton()
        self.btn_serie.clicked.connect(self.premi_serie)
        self.btn_termina = QPushButton()
        self.btn_termina.clicked.connect(self.termina_esercizio)

        pulsanti = QHBoxLayout()
        pulsanti.setSpacing(16)
        pulsanti.addWidget(self.btn_serie, 3)
        pulsanti.addWidget(self.btn_termina, 2)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 24, 32, 32)
        layout.addWidget(
            self.link_impostazioni, alignment=Qt.AlignmentFlag.AlignRight
        )
        layout.addWidget(self.lbl_esercizio)
        layout.addWidget(self.lbl_kg)
        layout.addWidget(self.lbl_dettagli)
        layout.addStretch()
        layout.addWidget(self.lbl_stato)
        layout.addWidget(self.lbl_timer)
        layout.addStretch()
        layout.addLayout(pulsanti)

        self.tick = QTimer(self)
        self.tick.setInterval(100)
        self.tick.timeout.connect(self.aggiorna_timer)
        self.tick.start()
        self.aggiorna()

    def _etichetta(self, dimensione: int, grassetto: bool = False) -> QLabel:
        etichetta = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        etichetta.setWordWrap(True)
        peso = "bold" if grassetto else "normal"
        etichetta.setStyleSheet(f"font-size: {dimensione}px; font-weight: {peso};")
        return etichetta

    def _sfondo(self, colore: str) -> None:
        # Solo i figli diretti: i dialoghi mantengono lo stile di sistema.
        stile = f"""
            #finestra {{ background-color: {colore}; }}
            #finestra > QLabel {{ color: white; background: transparent; }}
            #finestra > QPushButton {{
                font-size: 24px; font-weight: bold; padding: 22px;
                border: none; border-radius: 12px;
                background: white; color: #111827;
            }}
            #finestra > QPushButton:pressed {{ background: #d1d5db; }}
            #finestra > QPushButton:disabled {{
                background: rgba(255,255,255,60); color: rgba(255,255,255,120);
            }}
        """
        if stile != self.styleSheet():
            self.setStyleSheet(stile)

    # Azioni

    def changeEvent(self, evento) -> None:
        # I pop-up iniziali si aprono solo quando la finestra è diventata attiva.
        if (
            evento.type() == QEvent.Type.ActivationChange
            and self.isActiveWindow()
            and not self.attivata
        ):
            self.attivata = True
            QTimer.singleShot(0, self._avvio_automatico)
        super().changeEvent(evento)

    def _avvio_automatico(self) -> None:
        # Un clic sul pulsante può aver già aperto un pop-up o la scheda.
        if self.stato == "iniziale" and not QApplication.activeModalWidget():
            self.avvia()

    def avvia(self) -> None:
        """Dalla schermata iniziale all'allenamento: prima le cartelle, poi la scheda."""
        if self.impostazioni.complete():
            self.carica_scheda()
        else:
            self.apri_impostazioni()

    def carica_scheda(self) -> None:
        percorso = self.scheda or scegli_scheda(self.impostazioni.cartella_schede, self)
        self.scheda = None
        esercizi = apri_scheda(percorso, self) if percorso else None
        if esercizi:
            self.esercizi = esercizi
            self.stato = "pronto"
        self.aggiorna()

    def premi_serie(self) -> None:
        if self.stato == "iniziale":
            self.avvia()
            return
        if self.stato == "fine":
            self.close()
            return
        if self.stato == "serie":
            self._registra_serie()
            self.stato = "recupero"
        else:
            self.stato = "serie"
        self.inizio = time.time()
        self.aggiorna()

    def _registra_serie(self) -> None:
        esercizio = self.esercizi[self.indice]
        blocco = esercizio.blocco(self.serie_fatte)
        self.serie_fatte += 1
        self.recuperi = blocco.recuperi
        self.registro.append({
            "data": date.today().isoformat(),
            "ora": datetime.now().strftime("%H:%M:%S"),
            "esercizio": esercizio.nome,
            "serie": self.serie_fatte,
            "peso": f"{blocco.peso:g}",
            "intensità": f"{blocco.intensita:g}",
            "ripetizioni": blocco.ripetizioni,
        })

    def termina_esercizio(self) -> None:
        self.indice += 1
        self.serie_fatte = 0
        if self.indice < len(self.esercizi):
            self.stato = "pronto"
        else:
            self.stato = "fine"
            self.salva()
        self.aggiorna()

    def salva(self) -> bool:
        if not self.registro:
            return True
        try:
            percorso = salva_sessione(self.registro, self.impostazioni.cartella_sessioni)
        except OSError as errore:
            QMessageBox.critical(self, "Salvataggio non riuscito", str(errore))
            return False
        self.salvato = True
        self.lbl_stato.setText(f"Salvato in {percorso.name}")
        return True

    def apri_impostazioni(self) -> None:
        dialogo = FinestraImpostazioni(self.impostazioni, self)
        if dialogo.exec() != QDialog.DialogCode.Accepted:
            return
        precedenti, self.impostazioni = self.impostazioni, dialogo.impostazioni
        cambiata = self.impostazioni.cartella_schede != precedenti.cartella_schede
        non_iniziato = self.stato == "pronto" and self.indice == 0
        # Ad allenamento iniziato la nuova scheda vale dal prossimo avvio.
        if self.stato == "iniziale" or (non_iniziato and cambiata):
            self.carica_scheda()

    # Visualizzazione

    def aggiorna(self) -> None:
        self.btn_termina.setVisible(self.stato not in ("iniziale", "fine"))
        if self.stato == "iniziale":
            complete = self.impostazioni.complete()
            self.lbl_esercizio.setText("Benvenuto in")
            self.lbl_kg.setText("Power")
            self.lbl_dettagli.setText(
                "Scegli la scheda per iniziare"
                if complete
                else "Per iniziare, scegli le cartelle di schede e sessioni"
            )
            self.btn_serie.setText("APRI SCHEDA" if complete else "CONFIGURA CARTELLE")
            self._sfondo(COLORE_PRONTO)
            return
        if self.stato == "fine":
            self.lbl_esercizio.setText("Allenamento completato")
            self.lbl_kg.setText(str(len(self.registro)))
            self.lbl_dettagli.setText("serie svolte")
            if not self.registro:
                self.lbl_stato.setText("Nessuna serie da salvare")
            elif not self.salvato:
                self.lbl_stato.setText("Non salvato: chiudi per riprovare")
            self.lbl_timer.clear()
            self.btn_serie.setText("CHIUDI")
            self._sfondo(COLORE_PRONTO)
            return

        esercizio = self.esercizi[self.indice]
        # Durante il recupero mostra già i kg della prossima serie.
        blocco = esercizio.blocco(self.serie_fatte)
        self.lbl_esercizio.setText(
            f"{esercizio.nome.upper()}  ({self.indice + 1}/{len(self.esercizi)})"
        )
        self.lbl_kg.setText(f"{blocco.peso:g} kg")
        self.lbl_dettagli.setText(
            f"Serie {self.serie_fatte + 1}  ·  {blocco.ripetizioni} ripetizioni"
            f"  ·  {blocco.intensita:g}%"
        )
        self.btn_serie.setText("FINE SERIE" if self.stato == "serie" else "INIZIA SERIE")
        ultimo = self.indice == len(self.esercizi) - 1
        self.btn_termina.setText("TERMINA ALLENAMENTO" if ultimo else "TERMINA ESERCIZIO")
        self.btn_termina.setEnabled(self.stato != "serie")
        self.aggiorna_timer()

    def aggiorna_timer(self) -> None:
        trascorsi = int(time.time() - self.inizio)
        if self.stato == "pronto":
            self.lbl_stato.setText("Pronto")
            self.lbl_timer.setText("0:00")
            self._sfondo(COLORE_PRONTO)
        elif self.stato == "serie":
            self.lbl_stato.setText("Serie in corso")
            self.lbl_timer.setText(formatta_tempo(trascorsi))
            self._sfondo(COLORE_SERIE)
        elif self.stato == "recupero":
            self._aggiorna_recupero(trascorsi)

    def _aggiorna_recupero(self, trascorsi: int) -> None:
        rimasti = [r for r in self.recuperi if r > trascorsi]
        if not rimasti:
            oltre = trascorsi - max(self.recuperi, default=0)
            self.lbl_stato.setText("Recupero terminato")
            self.lbl_timer.setText(f"+{formatta_tempo(oltre)}")
            self._sfondo(COLORE_SCADUTO)
            return
        primo = len(rimasti) == len(self.recuperi)
        if len(self.recuperi) == 1:
            testo = "Recupero"
        elif primo:
            testo = "Recupero minimo"
        else:
            testo = "Puoi partire  ·  recupero massimo tra"
        self.lbl_stato.setText(testo)
        self.lbl_timer.setText(formatta_tempo(rimasti[0] - trascorsi))
        self._sfondo(COLORE_RECUPERO_1 if primo else COLORE_RECUPERO_2)

    def closeEvent(self, evento) -> None:
        if not self.registro or self.salvato:
            evento.accept()
            return
        B = QMessageBox.StandardButton
        scelta = QMessageBox.question(
            self, "Allenamento non salvato", "Salvare le serie svolte finora?",
            B.Save | B.Discard | B.Cancel, B.Save,
        )
        if scelta == B.Discard or (scelta == B.Save and self.salva()):
            evento.accept()
        else:
            evento.ignore()


def main() -> int:
    app = QApplication(sys.argv)
    scheda = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    finestra = Finestra(Impostazioni.carica(), scheda)
    finestra.show()
    finestra.raise_()
    finestra.activateWindow()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
