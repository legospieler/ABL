# ABL eMH1 – Home Assistant Integration

Eigenständige Home-Assistant-Integration für die ABL eMH1 Wallbox.

## Entwicklungsstand

**0.1.0-dev1 – Integrationsgrundlage**

Dieses Repository beginnt bewusst ohne Übernahme von bestehendem Diagnose- oder Wallbox-Code. Der aktuelle Stand enthält nur das Home-Assistant-Grundgerüst:

- Einrichtung über die Home-Assistant-Konfigurationsoberfläche
- Auswahl des seriellen Gerätepfads und der Baudrate
- eindeutige Zuordnung einer seriellen Schnittstelle
- Diagnose-Entität für den Implementierungsstand
- sauberes Laden und Entladen der Integration

Es findet aktuell **keine serielle Kommunikation** statt. Es werden keine Modbus-Register gelesen und keine Schreibbefehle gesendet. Registeradressen, Telegramme, Prüfsummen und Steuerbefehle werden erst implementiert, wenn sie durch belastbare Dokumentation oder aufgezeichnete Buskommunikation bestätigt sind.

## Geplante Entwicklung

1. Verifizierte read-only Kommunikation mit der ABL eMH1
2. Tests für Telegrammaufbau, Antwortdekodierung, Prüfsummen und Fehlerfälle
3. IEC-Zustandsrückmeldung A/B/C/D aus der Wallbox
4. Ladestromregelung und getrennte physische Wallbox-Ladefreigabe
5. EVCC-Freigabe mit sicherer Soft-Disable-Logik
6. optionale, rückmeldeüberwachte 1-/3-Phasenumschaltung

## Installation

Während der Entwicklung kann der Ordner `custom_components/abl` nach `config/custom_components/abl` kopiert werden. Home Assistant anschließend neu starten und **Einstellungen → Geräte & Dienste → Integration hinzufügen → ABL eMH1** auswählen.

## Lizenz

Dieses Projekt steht unter GNU Affero General Public License v3 oder später. Siehe [LICENSE](LICENSE).
