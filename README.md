<div align="center">

<img src="icon.png" width="76" alt="Island">

# Island

Динамический островок в верхней части экрана для Windows.  
[Скачать v1.0.0](https://github.com/MrNeoner/Island/releases/latest/download/Island_Setup.exe) · [Все релизы](https://github.com/MrNeoner/Island/releases) · [English version](#english)

<br>

<table>
  <tr>
    <td align="center"><img src="docs/music.png" width="420" alt="Island Music"><br><sub>Музыка, визуализатор, Shuffle, Repeat и лайки</sub></td>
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

Автономный установщик Windows (`Island_Setup.exe`, ~29 МБ, не требует Python):

- [Скачать Island v1.0.0 для Windows](https://github.com/MrNeoner/Island/releases/latest/download/Island_Setup.exe)
- [Все релизы](https://github.com/MrNeoner/Island/releases)

Установщик добавляет **Island** в поиск Windows (`Win -> Island`) и опционально включает автозапуск при старте системы.

## Возможности

- **Музыка и визуализатор** — управление треками для Spotify, Яндекс Музыки, SoundCloud, Apple Music и браузеров (Windows SMTC), живой FFT-эквалайзер (WASAPI loopback), плавная перемотка, кнопки **Shuffle**, **Repeat** (`Выкл / Плейлист / 1 трек`) и **Лайк** через официальный Spotify OAuth2 (сессия сохраняется локально на ПК).
- **Полка файлов (File Shelf)** — перетаскивай файлы, картинки или текст на островок и вытягивай обратно в Telegram, браузер или любую папку. Поддерживает двустороннюю синхронизацию с **Drop**.
- **Умный буфер обмена** — история последних скопированных фрагментов с вставкой в один клик.
- **Таймер и монитор системы** — пресеты, ввод своего времени кликом по циферблату, а также загрузка CPU/RAM в реальном времени.
- **Плавность 120 FPS и чистый интерфейс** — пружинная физика раскрытия, 6 тем оформления (`Сакура`, `Керамика`, `Тёплый крем`, `Матча`, `Эспрессо`, `OLED Чёрный`), 5 встроенных FreeType-шрифтов, кастомное меню в трее и отдельное анимированное окно настроек с переключателем автозапуска.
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
[Download v1.0.0](https://github.com/MrNeoner/Island/releases/latest/download/Island_Setup.exe) · [All Releases](https://github.com/MrNeoner/Island/releases)

</div>

## Features

- **Music & Visualizer** — universal media controls via Windows SMTC (Spotify, YouTube Music, SoundCloud, Apple Music, browsers), real-time WASAPI loopback FFT equalizer, smooth timeline scrubbing, **Shuffle**, **Repeat** (`Off / List / Track`), and **Like** via official Spotify OAuth2 PKCE with persistent local session.
- **File Drop Shelf** — drop files, images, or text onto the island and drag them straight into any app, with two-way sync to **Drop**.
- **Smart Clipboard** — instant access to recent clipboard history with one-click paste.
- **Timer & System Monitor** — presets, custom click-to-edit timer input, and live CPU/RAM metrics.
- **120 FPS & Clean UI** — silky spring animations, 6 curated themes (`Sakura`, `Ceramic`, `Warm Cream`, `Matcha`, `Espresso`, `OLED Black`), 5 bundled FreeType fonts, custom tray menu, and animated standalone Settings window with Windows autostart toggle.
- **Bilingual UI** — instant switching between Russian and English.

## Run from Source

```bash
pip install -r requirements.txt
python island.py
```

## License

MIT — see [LICENSE](LICENSE).
