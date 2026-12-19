# AppCommand answers of an AVR-X1700H

Real answers of an AVR-X1700H (firmware D400-9173-9071-9031, CommApiVers 0301) in standby, recorded by TheEvilCoder42 on 2026-12-19. Nothing in them identifies the receiver.

- `AppCommand-standby.xml`: the answer to one POST of ten commands in two `<tx>` roots of five: GetSurroundModeStatus, GetToneControl, GetAllZonePowerStatus, GetAllZoneVolume, GetAllZoneSource, GetAllZoneMuteStatus, GetSubwooferLevel, GetECO, GetDimmer, GetAutoStandby, in this order.
- `AppCommand0300-standby.xml`: the answer to GetAudyssey, GetAudioDelay, GetSurroundParameter (lfe, sw) and GetSpeakerPreset in one `<tx>`.
