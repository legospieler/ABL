# ABL eMH1 – Home Assistant Integration

Eigenständige Home-Assistant-Integration für die ABL eMH1 Wallbox.

## Entwicklungsstand

**0.1.0-dev3 – Read-only Modbus-ASCII-Parser**

Die Integration öffnet eine serielle Verbindung, verarbeitet den Bytestrom unabhängig von den Lesegrenzen und erkennt vollständige Modbus-ASCII-Telegramme.

- Einrichtung über die Home-Assistant-Konfigurationsoberfläche
- Auswahl des seriellen Gerätepfads und der Baudrate
- Read-only RS485-Empfang über Home Assistants serialx-Laufzeit
- automatische Wiederverbindung nach Verbindungsfehlern
- Erkennung von ':'-Start, CRLF-Ende, ASCII-Hex-Nutzdaten und Modbus-LRC
- Prüfung der LRC-Prüfsumme und Verwerfen fehlerhafter Telegramme
- Diagnose-Entität mit Verbindungsstatus, Byte-/Telegrammzähler, ungültigen Telegrammen und letztem gültigen Hex-Telegramm

### Protokollrahmen

Die Telegrammabgrenzung folgt dem standardisierten Modbus-ASCII-Rahmen: Doppelpunkt als Startzeichen, ASCII-Hexadezimalzeichen für Adresse/PDU/LRC und CRLF als Abschluss. Die LRC-Prüfung erfolgt über die dekodierten Bytes; die Summe einschließlich LRC muss modulo 256 null ergeben. Der Parser verarbeitet fragmentierte und zusammengefasste serielle Lesevorgänge ohne zeitbasierte Abgrenzung.

Es werden weiterhin keine Bytes an die Wallbox gesendet. Registerinhalte, ABL-spezifische Funktions-/Adressbelegung und Schreibbefehle werden noch nicht dekodiert oder verwendet. Die konkreten ABL-Geräteparameter (insbesondere Baudrate und Parität) müssen vor dem Hardwareeinsatz mit der Herstellerunterlage abgeglichen werden.

Für die serielle Kommunikation wird Home Assistants serialx verwendet. Dafür ist Home Assistant 2026.5 oder neuer erforderlich.

## Geplante Entwicklung

1. ABL-spezifische Telegramminhalte anhand belastbarer Dokumentation und Busmitschnitten dekodieren
2. IEC-Zustandsrückmeldung A/B/C/D aus der Wallbox
3. Verifizierte Ladestromregelung und getrennte physische Wallbox-Ladefreigabe
4. EVCC-Freigabe mit sicherer Soft-Disable-Logik
5. optionale, rückmeldeüberwachte 1-/3-Phasenumschaltung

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

Die Hex-Telegramme erscheinen im Home-Assistant-Protokoll. Mitschnitte vor dem Teilen auf möglicherweise enthaltene Geräte- oder Nutzdaten prüfen.

## Lizenz

Dieses Projekt steht unter GNU Affero General Public License v3 oder später. Siehe LICENSE.
