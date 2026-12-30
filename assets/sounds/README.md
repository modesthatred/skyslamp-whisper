# Звуки Skyslamp Whisper

Все звуковые сигналы приложения — фрагменты оригинальных мелодий **Skyslamp**
(автора проекта). Это не сторонние сэмплы. Файлы специально обрезаны и смешаны
в моно для мгновенного воспроизведения через `sounddevice`.

| Файл | Событие | Мелодия-источник | По умолчанию |
| --- | --- | --- | --- |
| `start.wav` | начало записи | «Sand start» | вкл |
| `transcribe.wav` | начало распознавания | «Your Soul» (transcribe) | выкл |
| `finished.wav` | текст вставлен | «Your Soul» (pasted-finished) | вкл |
| `cancel.wav` | отмена активной сессии | «Spr!te stop» | вкл |
| `pause.wav` | пауза / продолжение | «Dark pause» | выкл |
| `stop.wav` | конец записи, перед распознаванием | «Spr!te stop» | выкл |
| `beep.wav` | ничего не распознано | короткий служебный сигнал | выкл |

В `masters/` лежат оригинальные стерео-фрагменты (48 кГц) для будущих версий и
ремастеринга; приложение их не проигрывает. Переключатели и громкость — в
`Настройки → Звук`.

Мастер-файлы:
- `Skyslamp -  Your Soul pasted-finished.wav`
- `Skyslamp -  Your Soul trancr.wav`
- `Skyslamp - Dark pause.wav`
- `Skyslamp - Sand start.wav`
- `Skyslamp - Spr!te stop.wav`
