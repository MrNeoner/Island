<div align="center">

<img src="icon.png" width="76" alt="Island">

# Island

Динамический островок в верхней части экрана для Windows.  
[Скачать v1.3.0](https://github.com/MrNeoner/Island/releases/latest/download/Island_Setup.exe) · [Все релизы](https://github.com/MrNeoner/Island/releases) · [English version](#english)

<br>

<table>
  <tr>
    <td align="center"><img src="docs/music_v11.png" width="420" alt="Island Music"><br><sub>Музыка, адаптация под обложку, ASCII-фон, Shuffle, Repeat и лайки</sub></td>
    <td align="center"><img src="docs/shelf.png" width="420" alt="Island Shelf"><br><sub>Полка файлов и синхронизация с Drop</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/clipboard.png" width="420" alt="Island Clipboard"><br><sub>Умный буфер обмена</sub></td>
    <td align="center"><img src="docs/timer.png" width="420" alt="Island Timer"><br><sub>Таймер с ручным вводом времени</sub></td>
  </tr>
</table>

</div>

---

## Скачать

Автономный установщик Windows (`Island_Setup.exe`, ~32 МБ, не требует Python):

- [Скачать Island v1.3.0 для Windows](https://github.com/MrNeoner/Island/releases/latest/download/Island_Setup.exe)
- [Все релизы](https://github.com/MrNeoner/Island/releases)

Установщик добавляет **Island** в поиск Windows (`Win -> Island`) и опционально включает автозапуск при старте системы.

## Возможности

- **Музыка, визуализатор и живой текст песен** — управление треками для Spotify, Яндекс Музыки, SoundCloud, Apple Music и браузеров (Windows SMTC), живой FFT-эквалайзер (WASAPI loopback), плавная перемотка с подсказкой точного времени при наведении, кнопки **Shuffle**, **Repeat** (`Выкл / Плейлист / 1 трек`), **Лайк** через Spotify OAuth2 PKCE, синхронизированный текст песен (LRCLIB) с 3 эффектами (**Заливка**, **Караоке**, **По буквам**), сдвигом синхронизации, опциональным **переводом (RU)** или **ромадзи (JP)** под строкой, а также полноценный режим просмотра текста в раскрытом плеере с перемоткой по клику.
- **Индикатор микрофона / камеры и погода в простое** — минималистичная векторная иконка микрофона/камеры при активном использовании приложениями (клик по микрофону мгновенно мутит его) и текущая погода с векторной иконкой рядом с часами (Open-Meteo, авто по IP или город в настройках).
- **Discord Rich Presence** — статус «Слушает ...» с названием текущего плеера, обложкой, альбомом, живым прогресс-баром и кликабельными ссылками на трек, артиста и альбом (подключается со своим Application ID в настройках).
- **Живые 2D ASCII-фоны и цвета из обложки** — процедурные фоны (**Облачка**, **Волны**, **Сакура**, **Звёзды**, **Выкл**) с кэшированием тайлов и экспериментальный режим адаптации палитры островка под цвета обложки трека.
- **Полка файлов (File Shelf)** — перетаскивай файлы, картинки или текст на островок и вытягивай обратно в Telegram, браузер или любую папку. Поддерживает двустороннюю синхронизацию с **Drop**.
- **Умный буфер обмена** — история последних скопированных фрагментов с вставкой в один клик.
- **Таймер, Секундомер и монитор системы** — пресеты, ввод своего времени кликом по циферблату, встроенный **Секундомер с кругами**, мягкий синтезированный звонок и визуальное уведомление в островке, а также загрузка CPU/RAM в реальном времени.
- **Плавность, обновления из приложения и стартовый гайд** — пружинная физика, 6 тем оформления, 5 FreeType-шрифтов с автоподбором японских шрифтов, интерактивный стартовый гайд, оптимизация под Windows 10 и 11 и установка обновлений в один клик прямо из настроек.
- **Два языка интерфейса** — мгновенное переключение между русским и английским.

## Запуск из исходников

```bash
pip install -r requirements.txt
python island.py
```

---

<a id="english"></a>

<div align="center">

# Island

A dynamic top-center utility island for Windows.  
[Download v1.3.0](https://github.com/MrNeoner/Island/releases/latest/download/Island_Setup.exe) · [All Releases](https://github.com/MrNeoner/Island/releases)

</div>

## Features

- **Music, Visualizer & Live Lyrics** — universal media controls via Windows SMTC (Spotify, YouTube Music, SoundCloud, Apple Music, browsers), real-time WASAPI loopback FFT equalizer, smooth timeline scrubbing with hover time tooltips, **Shuffle**, **Repeat** (`Off / List / Track`), **Like** via official Spotify OAuth2 PKCE, synced lyrics (LRCLIB) with 3 reveal effects (**Fill**, **Karaoke**, **Typewriter**), manual sync offset, optional **Translation (RU)** or **Romaji (JP)** subtitles, and an expanded scrolling lyrics view with click-to-seek.
- **Mic / Camera Indicator & Idle Weather** — minimalist vector microphone/camera indicator whenever an app is listening (click the mic icon to mute instantly) and live temperature with vector weather icons next to the clock when idle (Open-Meteo, auto IP or custom city).
- **Discord Rich Presence** — native Listening status with active player name, album art, album title, live timestamps, and clickable track/artist/album links (opt-in with your own Application ID in Settings).
- **Live 2D ASCII Backgrounds & Cover Color Sync** — cached procedural backgrounds (**Clouds**, **Waves**, **Sakura**, **Stars**, **Off**) plus an experimental Cover Colors mode that adapts the island palette to the current album art.
- **File Drop Shelf** — drop files, images, or text onto the island and drag them straight into any app, with two-way sync to **Drop**.
- **Smart Clipboard** — instant access to recent clipboard history with one-click paste.
- **Timer, Stopwatch & System Monitor** — presets, custom click-to-edit timer, built-in **Stopwatch with laps**, synthesized crystalline chime with visual Island completion alert, and live CPU/RAM metrics.
- **Optimized UI, Welcome Guide & In-App Updates** — silky spring animations, 6 curated themes, 5 bundled FreeType fonts with weight-matched Japanese font pairing, interactive first-launch visual guide, Windows 10 & 11 optimizations, and 1-click silent updates directly from Settings.
- **Bilingual UI** — instant switching between Russian and English.

## Run from Source

```bash
pip install -r requirements.txt
python island.py
```

## License

MIT — see [LICENSE](LICENSE).
