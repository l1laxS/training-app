import csv
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import power

INTESTAZIONE = "esercizio, peso, intensità, serie, ripetizioni, recupero 1, recupero 2\n"
SCHEDA = INTESTAZIONE + (
    "panca, 80, 100, 1, 5, 3:00, 5:00 \n"
    "panca, 72, 90, 1, 5, 2:00, \n"
    "panca, 64, 80, 1, 5, 0:45, 0:90 \n"
    "squat, 100, 100, 1, 5, 3:00, 5:00\n"
)


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def impostazioni_isolate(tmp_path):
    """I test non leggono né scrivono le impostazioni reali dell'utente."""
    QSettings.setPath(
        QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path / "conf")
    )


@pytest.fixture
def scheda(tmp_path):
    percorso = tmp_path / "schede" / "scheda.csv"
    percorso.parent.mkdir()
    percorso.write_text(SCHEDA, encoding="utf-8")
    return percorso


@pytest.fixture
def orologio(monkeypatch):
    adesso = SimpleNamespace(valore=1000.0)
    monkeypatch.setattr(power, "time", SimpleNamespace(time=lambda: adesso.valore))
    return adesso


@pytest.fixture
def finestra(app, scheda, tmp_path, orologio):
    (tmp_path / "sessioni").mkdir()
    finestra = power.Finestra(
        power.Impostazioni(scheda.parent, tmp_path / "sessioni")
    )
    finestra.avvia()
    return finestra


def fai_serie(finestra):
    finestra.btn_serie.click()
    finestra.btn_serie.click()


# Scheda


def test_leggi_scheda(scheda):
    panca, squat = power.leggi_scheda(scheda)
    assert (panca.nome, squat.nome) == ("panca", "squat")
    assert [b.peso for b in panca.blocchi] == [80, 72, 64]
    assert [b.recuperi for b in panca.blocchi] == [[180, 300], [120], [45, 90]]


def test_ultimo_blocco_si_ripete(scheda):
    panca = power.leggi_scheda(scheda)[0]
    assert [panca.blocco(n).peso for n in range(6)] == [80, 72, 64, 64, 64, 64]


def test_formato_excel_italiano(tmp_path):
    percorso = tmp_path / "excel.csv"
    testo = INTESTAZIONE.replace(",", ";") + "panca;72,5;90%;1;5;2:00\n"
    percorso.write_text(testo, encoding="utf-8-sig")
    blocco = power.leggi_scheda(percorso)[0].blocchi[0]
    assert (blocco.peso, blocco.intensita, blocco.recuperi) == (72.5, 90, [120])


@pytest.mark.parametrize(
    ("testo", "messaggio"),
    [
        ("", "Colonne mancanti"),
        ("esercizio, peso\n", "Colonne mancanti"),
        (INTESTAZIONE, "non contiene esercizi"),
        (INTESTAZIONE + "panca, tanto, 100, 1, 5, 3:00,\n", "Riga 2"),
    ],
)
def test_scheda_non_valida(tmp_path, testo, messaggio):
    percorso = tmp_path / "errata.csv"
    percorso.write_text(testo, encoding="utf-8")
    with pytest.raises(ValueError, match=messaggio):
        power.leggi_scheda(percorso)


# Allenamento


def test_colori_con_due_recuperi(finestra, orologio):
    fai_serie(finestra)
    assert finestra.lbl_kg.text() == "72 kg"  # già quelli della prossima serie
    for secondi, colore, timer in [
        (179, power.COLORE_RECUPERO_1, "0:01"),
        (180, power.COLORE_RECUPERO_2, "2:00"),
        (299, power.COLORE_RECUPERO_2, "0:01"),
        (300, power.COLORE_SCADUTO, "+0:00"),
    ]:
        orologio.valore = 1000 + secondi
        finestra.aggiorna_timer()
        assert colore in finestra.styleSheet()
        assert finestra.lbl_timer.text() == timer


def test_sessione_completa_salvata(finestra, tmp_path):
    for _ in range(4):
        fai_serie(finestra)
    finestra.btn_termina.click()
    assert finestra.lbl_kg.text() == "100 kg"
    fai_serie(finestra)
    finestra.btn_termina.click()

    assert finestra.stato == "fine" and finestra.salvato
    (percorso,) = (tmp_path / "sessioni").iterdir()
    with open(percorso, newline="", encoding="utf-8") as f:
        righe = list(csv.DictReader(f))
    assert percorso.name == f"allenamento_{righe[0]['data']}.csv"
    assert [(r["esercizio"], r["serie"], r["peso"]) for r in righe] == [
        ("panca", "1", "80"),
        ("panca", "2", "72"),
        ("panca", "3", "64"),
        ("panca", "4", "64"),
        ("squat", "1", "100"),
    ]


def test_salvataggio_non_sovrascrive(tmp_path):
    serie = [{"data": "2027-01-01", "peso": "80"}]
    primo = power.salva_sessione(serie, tmp_path)
    secondo = power.salva_sessione(serie, tmp_path)
    assert (primo.name, secondo.name) == (
        "allenamento_2027-01-01.csv",
        "allenamento_2027-01-01_2.csv",
    )


# Impostazioni


def test_nessuna_cartella_predefinita():
    impostazioni = power.Impostazioni.carica()
    assert impostazioni == power.Impostazioni(None, None)
    assert not impostazioni.complete()


def test_impostazioni_salvate(app, tmp_path):
    dialogo = power.FinestraImpostazioni(power.Impostazioni.carica())
    dialogo.txt_schede.setText(str(tmp_path))
    dialogo.txt_sessioni.setText(str(tmp_path / "nuova"))
    dialogo.accept()
    assert (tmp_path / "nuova").is_dir()
    assert power.Impostazioni.carica() == power.Impostazioni(tmp_path, tmp_path / "nuova")


@pytest.mark.parametrize(
    ("schede", "messaggio"), [("", "Scegli la cartella"), ("relativa", "assoluto")]
)
def test_impostazioni_non_valide(app, tmp_path, schede, messaggio):
    prima = power.Impostazioni.carica()
    dialogo = power.FinestraImpostazioni(prima)
    dialogo.txt_schede.setText(schede)
    dialogo.txt_sessioni.setText(str(tmp_path))
    dialogo.accept()
    assert messaggio in dialogo.lbl_errore.text()
    assert power.Impostazioni.carica() == prima


def test_unica_scheda_aperta_senza_chiedere(scheda):
    assert power.scegli_scheda(scheda.parent) == scheda


# Schermata iniziale


@pytest.fixture
def configura(monkeypatch):
    """Sostituisce il pop-up: salva le cartelle date, o annulla se mancano."""

    def imposta(*cartelle):
        aperture = []

        def exec_(dialogo):
            aperture.append(dialogo)
            if cartelle:
                dialogo.txt_schede.setText(str(cartelle[0]))
                dialogo.txt_sessioni.setText(str(cartelle[1]))
                dialogo.accept()
            return dialogo.result()

        monkeypatch.setattr(power.FinestraImpostazioni, "exec", exec_)
        return aperture

    return imposta


def test_senza_cartelle_chiede_la_configurazione(app, scheda, tmp_path, configura):
    finestra = power.Finestra(power.Impostazioni.carica())
    assert finestra.stato == "iniziale" and finestra.btn_termina.isHidden()

    aperture = configura()  # l'utente annulla: non si può iniziare
    finestra.avvia()
    assert len(aperture) == 1 and finestra.stato == "iniziale"
    assert finestra.btn_serie.text() == "CONFIGURA CARTELLE"

    configura(scheda.parent, tmp_path / "sessioni")
    finestra.btn_serie.click()
    assert finestra.stato == "pronto" and finestra.lbl_kg.text() == "80 kg"
    assert not finestra.btn_termina.isHidden()


@pytest.mark.parametrize("mancante", ["schede", "sessioni"])
def test_cartella_mancante_richiede_la_configurazione(
    app, scheda, tmp_path, configura, mancante
):
    cartelle = {"schede": scheda.parent, "sessioni": tmp_path}
    cartelle[mancante] = tmp_path / "eliminata"
    aperture = configura()
    finestra = power.Finestra(
        power.Impostazioni(cartelle["schede"], cartelle["sessioni"])
    )
    finestra.avvia()
    assert len(aperture) == 1 and finestra.stato == "iniziale"


def test_cartelle_configurate_non_chiede_nulla(finestra):
    assert finestra.stato == "pronto" and finestra.lbl_kg.text() == "80 kg"


def test_scheda_annullata_resta_sulla_schermata_iniziale(app, tmp_path, monkeypatch):
    monkeypatch.setattr(power, "scegli_scheda", lambda *_: None)
    finestra = power.Finestra(power.Impostazioni(tmp_path, tmp_path))
    finestra.avvia()
    assert finestra.stato == "iniziale"
    assert finestra.btn_serie.text() == "APRI SCHEDA"


def test_scheda_da_riga_di_comando(app, scheda, tmp_path):
    finestra = power.Finestra(power.Impostazioni(tmp_path, tmp_path), scheda)
    finestra.avvia()
    assert finestra.stato == "pronto"


def test_popup_solo_con_finestra_attiva(app, configura, monkeypatch):
    finestra = power.Finestra(power.Impostazioni.carica())
    attiva_all_apertura = []
    avvia = finestra.avvia
    monkeypatch.setattr(
        finestra,
        "avvia",
        lambda: (attiva_all_apertura.append(finestra.isActiveWindow()), avvia()),
    )
    aperture = configura()
    app.processEvents()
    assert not aperture  # finestra non ancora mostrata

    finestra.show()
    finestra.activateWindow()
    QTest.qWait(100)
    assert attiva_all_apertura == [True] and len(aperture) == 1
    finestra.close()
