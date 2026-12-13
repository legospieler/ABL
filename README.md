# ABL eMH1 – Home Assistant Integration

Eigenständige Home-Assistant-Integration für die ABL eMH1 Wallbox.

## Entwicklungsstand

**0.1.0-dev2 – Read-only RS485-Empfang**

Die Integration kann jetzt eine serielle Verbindung öffnen, empfangene Bytes erfassen und rohe Empfangsblöcke protokollieren.

- Einrichtung über die Home-Assistant-Konfigurationsoberfläche
- Auswahl des seriellen Gerätepfads und der Baudrate
- Read-only RS485-Empfang über Home Assistants serialx-Laufzeit
- automatische Wiederverbindung nach Verbindungsfehlern
- Hex-Protokollierung empfangener Datenblöcke auf Debug-Level
- Diagnose-Entität mit Verbindungsstatus, Byte-/Blockzähler, letztem Empfang, letztem Hex-Block und letztem Fehler

### Wichtige Protokollgrenze

Die Empfangsblöcke werden anhand einer konfigurationsinternen Ruhezeit von 50 ms gruppiert. Das ist ausschließlich eine Hilfestellung für Mitschnitte. Es ist **keine bestätigte Telegrammgrenze des ABL-Protokolls**. Die Daten werden weder als gültige ABL-Telegramme bewertet noch dekodiert.

Es werden keine Bytes an die Wallbox gesendet. Es werden keine Modbus-Register gelesen oder Schreibbefehle ausgeführt. Die serielle Datenrahmung verwendet vorerst die Standardparameter der Serialx-Bibliothek; Baudrate und elektrische/protokollseitige Parameter müssen anhand belastbarer ABL-Unterlagen oder eines Referenzmitschnitts bestätigt werden.

Für die serielle Kommunikation wird Home Assistants serialx verwendet. Dafür ist Home Assistant 2026.5 oder neuer erforderlich.

## Geplante Entwicklung

1. ABL-Protokoll anhand belastbarer Dokumentation und Busmitschnitten identifizieren
2. Verifizierte Telegrammrahmen, Prüfsummen und Antwortdekodierung implementieren
3. IEC-Zustandsrückmeldung A/B/C/D aus der Wallbox
4. Verifizierte Ladestromregelung und getrennte physische Wallbox-Ladefreigabe
5. EVCC-Freigabe mit sicherer Soft-Disable-Logik
6. optionale, rückmeldeüberwachte 1-/3-Phasenumschaltung

## Installation

Während der Entwicklung kann der Ordner custom_components/abl nach config/custom_components/abl kopiert werden. Home Assistant anschließend neu starten und **Einstellungen → Geräte & Dienste → Integration hinzufügen → ABL eMH1** auswählen.

## Debug-Protokollierung

Zum Aktivieren der Rohdaten-Protokollierung in Home Assistant:

```yaml
logger:
  default: warning
  logs:
    custom_components.abl: debug
```

Die Hex-Blöcke erscheinen im Home-Assistant-Protokoll. Sie enthalten rohe Busdaten; Mitschnitte vor dem Teilen auf möglicherweise enthaltene Geräte- oder Nutzdaten prüfen.

## Lizenz

Dieses Projekt steht unter GNU Affero General Public License v3 oder später. Siehe LICENSE.
