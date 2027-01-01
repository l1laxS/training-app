"""Timer per allenamenti di powerlifting.

Uso: python power.py [scheda.csv]
"""

import csv
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

CARTELLA = Path(__file__).resolve().parent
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


# --- Interfaccia ------------------------------------------------------------


class Finestra(QWidget):
    def __init__(self, esercizi: list[Esercizio], cartella_sessioni: Path):
        super().__init__()
        self.esercizi = esercizi
        self.cartella_sessioni = cartella_sessioni
        self.indice = 0
        self.serie_fatte = 0  # nell'esercizio corrente
        self.registro: list[dict] = []
        self.stato = "pronto"  # pronto | serie | recupero | fine
        self.inizio = 0.0
        self.recuperi: list[int] = []
        self.salvato = False

        self.setWindowTitle("Power")
        self.setObjectName("finestra")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.resize(820, 680)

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
        stile = f"""
            #finestra {{ background-color: {colore}; }}
            QLabel {{ color: white; background: transparent; }}
            QPushButton {{
                font-size: 24px; font-weight: bold; padding: 22px;
                border: none; border-radius: 12px;
                background: white; color: #111827;
            }}
            QPushButton:pressed {{ background: #d1d5db; }}
            QPushButton:disabled {{ background: rgba(255,255,255,60); color: rgba(255,255,255,120); }}
        """
        if stile != self.styleSheet():
            self.setStyleSheet(stile)

    # Azioni

    def premi_serie(self) -> None:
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
            percorso = salva_sessione(self.registro, self.cartella_sessioni)
        except OSError as errore:
            QMessageBox.critical(self, "Salvataggio non riuscito", str(errore))
            return False
        self.salvato = True
        self.lbl_stato.setText(f"Salvato in {percorso.name}")
        return True

    # Visualizzazione

    def aggiorna(self) -> None:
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
            self.btn_termina.hide()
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
    if len(sys.argv) > 1:
        percorso = Path(sys.argv[1])
    else:
        percorso = CARTELLA / "scheda.csv"
        if not percorso.exists():
            scelto, _ = QFileDialog.getOpenFileName(None, "Apri scheda", "", "CSV (*.csv)")
            if not scelto:
                return 0
            percorso = Path(scelto)
    try:
        esercizi = leggi_scheda(percorso)
    except (OSError, ValueError) as errore:
        QMessageBox.critical(None, "Scheda non valida", f"{percorso}\n\n{errore}")
        return 1
    finestra = Finestra(esercizi, CARTELLA / "sessioni")
    finestra.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
