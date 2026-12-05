# ZillaOS Updates

OTA update repository for [ZillaStrike](https://github.com/Hackazillarex) on the M5Stack Cardputer Zero.

## Upgrading from v4.x or Earlier

If your Cardputer Zero is running ZillaStrike v4.x or earlier, you don't have the built-in OTA updater yet. Follow these steps from a computer on the same network as your Cardputer:

```bash
# 1. Download the latest ZillaStrike
curl -fsSL https://raw.githubusercontent.com/Hackazillarex/zillaos-updates/main/zillastrike.py -o ~/Downloads/zillastrike.py

# 2. Copy it to your Cardputer (replace <cardputer-ip> with your device's IP)
scp ~/Downloads/zillastrike.py pi@<cardputer-ip>:/tmp/zillastrike

# 3. Install and restart
ssh -t pi@<cardputer-ip> "sudo cp /tmp/zillastrike /usr/local/bin/zillastrike && sudo chmod 755 /usr/local/bin/zillastrike && sudo systemctl restart zillastrike"

# 4. Install radar dependencies (esptool + pyserial for T-Dongle support)
ssh -t pi@<cardputer-ip> "sudo pip install --break-system-packages esptool pyserial"

# 5. Create the firmware directory
ssh -t pi@<cardputer-ip> "sudo mkdir -p /usr/local/share/zillastrike"
```

After this, your Cardputer will have v5.0.0 with the built-in OTA updater. All future updates can be done directly from **Settings → Check for Updates**.

## Updating ZillaStrike (v5.0.0+)

ZillaStrike v5.0.0+ has built-in OTA updates.

1. Open **ZillaStrike** on your Cardputer Zero
2. Navigate to **Settings → Check for Updates**
3. If an update is available, select **Update ZillaStrike**
4. ZillaStrike will restart automatically

### Manual Update

If OTA isn't working, you can update manually from a computer on the same network:

```bash
curl -fsSL https://raw.githubusercontent.com/Hackazillarex/zillaos-updates/main/zillastrike.py -o ~/Downloads/zillastrike.py
scp ~/Downloads/zillastrike.py pi@<cardputer-ip>:/tmp/zillastrike
ssh -t pi@<cardputer-ip> "sudo cp /tmp/zillastrike /usr/local/bin/zillastrike && sudo chmod 755 /usr/local/bin/zillastrike && sudo systemctl restart zillastrike"
```

---

## WiFi Radar Setup (T-Dongle S3)

ZillaStrike v5.0.0 supports WiFi CSI-based motion/presence detection using the **LILYGO T-Dongle S3** (~$15 on AliExpress/Amazon).

### What You Need

- LILYGO T-Dongle S3 (ESP32-S3, USB-A form factor)
- A computer with Python 3 and `esptool` installed
- Your WiFi SSID and password

### Step 1: Install esptool

```bash
pip install esptool
```

### Step 2: Build the Firmware

The radar firmware needs your WiFi credentials compiled in. You'll need ESP-IDF and the esp-csi framework.

```bash
# Install ESP-IDF v5.5 (if you don't have it)
mkdir -p ~/esp && cd ~/esp
git clone -b v5.5 --recursive https://github.com/espressif/esp-idf.git
cd esp-idf && ./install.sh esp32s3
source export.sh

# Clone esp-csi
cd ~/esp
git clone https://github.com/espressif/esp-csi.git
cd esp-csi/examples/esp-radar/wifi_sensing_demo

# Set your WiFi credentials
idf.py menuconfig
# Navigate to: Example Configuration
#   → WiFi SSID: (your WiFi name)
#   → WiFi Password: (your WiFi password)
# Save and exit

# Set target and build
idf.py set-target esp32s3
idf.py build
```

### Step 3: Flash the T-Dongle S3

1. Plug the T-Dongle S3 into your computer's USB port
2. Find the serial port:
   - **Linux:** `ls /dev/ttyACM*` (usually `/dev/ttyACM0`)
   - **macOS:** `ls /dev/cu.usb*`
   - **Windows:** Check Device Manager → COM ports

```bash
# Flash from the build directory
cd ~/esp/esp-csi/examples/esp-radar/wifi_sensing_demo
idf.py -p /dev/ttyACM0 flash
```

Or using esptool directly with pre-built binaries:

```bash
esptool.py --chip esp32s3 -p /dev/ttyACM0 -b 460800 \
  --before default_reset --after hard_reset \
  write_flash \
  0x0 build/bootloader/bootloader.bin \
  0x8000 build/partition_table/partition-table.bin \
  0x10000 build/wifi_sensing_demo.bin
```

### Step 4: Use the Radar

1. Plug the flashed T-Dongle S3 into your Cardputer Zero's USB port
2. Open **ZillaStrike → Recon → WiFi Radar**
3. Select **Start Radar**
4. The TUI shows:
   - **CALIBRATING** — Dongle is learning the room (takes ~30 seconds)
   - **CLEAR** — No motion detected
   - **PRESENCE** — Someone is in the room
   - **MOTION DETECTED** — Active movement detected
5. Press **Z** or **ESC** to exit

### How It Works

WiFi CSI (Channel State Information) detects changes in WiFi signal patterns caused by human presence and movement. The T-Dongle S3 connects to your WiFi network and continuously analyzes signal variations — no cameras, no additional sensors needed.

---

## Troubleshooting

### "Cannot connect to update server"
- Make sure your Cardputer Zero has internet access
- Check: `curl -s https://raw.githubusercontent.com/Hackazillarex/zillaos-updates/main/version.json`

### "No dongle detected"
- Make sure the T-Dongle S3 is plugged into the USB port
- Check if it shows up: `ls /dev/ttyACM*`

### Dongle stuck on "Connecting..."
- Unplug and replug the T-Dongle S3
- Make sure the firmware was flashed with the correct WiFi credentials
- The dongle needs to be on the same WiFi network

### Radar always says "Calibrating"
- This is normal for the first ~30 seconds
- Stay still during calibration so it can learn the baseline
- If it stays on calibrating, the WiFi connection may have failed

---

## Repository Structure

```
zillaos-updates/
├── version.json          # Version manifest (checked by OTA)
├── zillastrike.py        # Latest ZillaStrike application
├── firmware/             # Pre-built dongle firmware (reference)
│   └── wifi_sensing_demo.bin
└── README.md
```

## License

MIT
