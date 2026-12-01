# Next steps

- [ ] Compile the starters in CI. Build the same Arduino sketch for Uno and Mega 2560, the ESP32 starter with ESP-IDF, and the FRDM-KL25Z starter with Zephyr. Check that each build produces firmware for its selected board.
- [ ] Verify the full workflow on one physical board. Start with `ano init`, build a sketch that prints a known message, upload it, and confirm the message appears in `ano serial`. Record the board, SDK version, port and baud rate so someone else can repeat the check.
- [ ] Add `ano doctor -t NAME` to check a target's prerequisites before building. For Arduino, report a missing `arduino-cli` executable and a missing board core separately, with the installation step for each.
