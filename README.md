<p align="center">
  <img src="apps/extension/assets/icon-128.png" width="96" alt="Fon">
</p>

# Fon

Fon listens to a meeting tab in Chrome or Dia while you work. When someone calls your name, it plays a chime and shows the question with a short recap. You can also follow topics, read a live transcript, and export meeting notes to Markdown.

Whisper and Qwen run locally on your Mac. Audio and transcripts stay on your device.

## Install on macOS

Requires macOS 13+, Homebrew, Chrome or Dia, and 8 GB of free space.

1. Download [Fon 0.2.0 for macOS](https://github.com/ubahwin/fon/releases/download/v0.2.0/Fon-0.2.0-macos.zip), unzip it, and run `Install Fon.command`. The installer downloads the models.
2. Open `chrome://extensions`, enable **Developer mode**, and use **Load unpacked** to select `~/Library/Application Support/Fon/app/apps/extension/dist`.
3. Launch `~/Applications/Fon.app` and keep Terminal open.
4. Set your name in **Settings (Настройки)**. On the meeting tab, click **Listen to this tab (Слушать эту вкладку)**.

## Run from source

Install Node.js and Python 3.11+ alongside the requirements above.

```bash
npm run setup
npm run build
npm run dev
```

Load `apps/extension/dist` as an unpacked extension. Run `npm test` to check the build.

[Installation guide](packaging/macos/INSTALL.md) · [Release guide](RELEASING.md) (in Russian)
