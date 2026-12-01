# Mobile Developer Keyboard (`STANDARD ABC` vs. `HACKER KEYS`) & Terminal Shortcuts

AIM-Connect's on-screen developer keyboard (`KB ON` in the subbar) suppresses mobile OS predictive text ghosting and ships with **two switchable layouts**:

1. **`STANDARD ABC` Mode (Sticky `Ctrl` + Full QWERTY + `123` / `FN`):**
   - Full alphabetic QWERTY deck with a **sticky `CTRL` modifier**, 3-state `SHIFT` (`off` / `shift` / `caps`), `123` symbol layer, and `FN` function-key layer (`F1`–`F12`, `INS`, `DEL`, `HOME`, `END`, `PGUP`, `PGDN`, `^C`, `^W`, `^U`, `^R`, `^L`).
   - Tap **`CTRL`** once to arm it, then tap any letter (`a`–`z`) to send the raw ASCII control byte (`0x01`–`0x1A`) directly to `tmux`, `readline`, or `vim`.
   - When the Split-Pane Monaco editor is open, keypresses route to Monaco **only** while the code editor actively holds text focus (`hasTextFocus()`), and otherwise go to your active terminal.
2. **`HACKER KEYS` Mode (1-Tap Action & Punctuation Deck):**
   - Compact 4-row quick-action deck without QWERTY letter rows—ideal when pairing with voice dictation (`🎤`) or driving interactive CLI menus.
   - Provides 1-tap `ESC`, `TAB`, `^C`, `^D`, `^Z`, `^L`, `PGUP`, `PGDN`, `HOME`, `END`, `/`, `-`, `|`, `~`, `_`, `:`, `;`, `"`, `'`, `BKSP`, `(`, `)`, `[`, `]`, `{`, `}`, `<`, `>`, `&&`, `/handoff`, `SPACE`, arrow keys (`←` `↓` `↑` `→`), and `ENTER ⏎`.

---

## Essential Sticky-`Ctrl` Shortcuts (in `STANDARD ABC` Mode)

### Navigation Speedhacks
* **`Ctrl` + `A`**: Jump cursor to the **start** of the current shell line.
* **`Ctrl` + `E`**: Jump cursor to the **end** of the current shell line.
* **`Ctrl` + `R`**: **Reverse history search** — tap `Ctrl+R`, then type a fragment of a previous command to autocomplete it.

### Line Editing Speedhacks
* **`Ctrl` + `W`**: Delete the word immediately before the cursor.
* **`Ctrl` + `U`**: Clear everything from the cursor back to the start of the line.
* **`Ctrl` + `K`**: Clear everything from the cursor to the end of the line.

### Process & Multiplexer Controls
* **`Ctrl` + `L`**: Clear and redraw the terminal viewport.
* **`Ctrl` + `C`** *(also a 1-tap key in `HACKER KEYS`)*: Send `SIGINT` to interrupt the foreground command.
* **`Ctrl` + `D`** *(also a 1-tap key in `HACKER KEYS`)*: Send `EOF` on an empty prompt.
* **`Ctrl` + `Z`** *(also a 1-tap key in `HACKER KEYS`)*: Suspend the foreground process (`fg` resumes it).
* **`Ctrl` + `B`**: Default `tmux` prefix key (e.g., `Ctrl+B` followed by `[` enters `tmux copy-mode`).
