# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community
# Copyright (c) 2026 Wonder Lantern Z30 contributors
# https://github.com/WonderLantern/wonder-lantern-z30
# See licenses/Wonder-Lantern.txt and THIRD_PARTY_NOTICES.md.
"""AF frame colour: green in focus / red not in focus / white otherwise for the
tracking box and the subject (person / animal) box, in AF-S, AF-C and AF-A alike; the
plain auto-area AF-C frames turn green in focus. See docs/af-frame-colour.md.

Upstream Z30 only (static analysis, camera snapshot SN000119): 0x1039C930 picks the live view
AF frame style from a table at 0x107277B0, 29 rows x 11 columns of u16:
- row = state code, five per group (0x1039C930 picks the group from the focus mode
  0xC237C7F9: 1 AF-S rows 0..4, 2 AF-C rows 5..9, 4 AF-F rows 10..14, 3 AF-A rows 15..19
  when the byte at +5 of the same block is 1 (AF-S like) and rows 20..24 when it is 2
  (AF-C like)): +0 AF not working, +1 a special state, +2 AF
  working with no result yet, +3 in focus, +4 not in focus (focus result
  0xC25A1E70: 2 / 1);
- column = frame kind (0x1039CC14, from AF-area mode 0xC237C7F8 and the tracking
  bytes 0xC237C815 / 0xC237C816): 0..6 the fixed AF-area modes, 7 plain
  auto-area, 8 auto-area with a detected subject (face / eye / animal box),
  9 tracking mode screen 1 (box shown, not tracking), 10 tracking;
- entry: low byte the colour code (2 = in focus, also what the in-focus indicator
  uses), high byte the display mode (0 hidden, 1 shown, 2 blinking).
Colour codes as the stock rows use them: 0 the subject / tracking box while
idle, 1 the AF point idle, 2 green, 3 the white screen-1 tracking box, 4 red
(not in focus, blinking), 5 the special state of columns 8..10 (yellow on the
camera at the start of a half-press, PR 36 review).

Z fc C 1.81 uses the same layout. Select the edited RAM table at lookup time.
"""
import struct

TABLE = 0x1072B78C
COLUMNS = 11
AF_S, AF_C, AF_F = 0, 5, 10     # first row of each focus mode (AF-F: movie, focus mode byte 4)
AF_A_S, AF_A_C = 15, 20         # AF-A (focus mode byte 3): AF-S like / AF-C like (byte +5 = 1 / 2)
IDLE, SPECIAL, WORKING, IN_FOCUS = 0, 1, 2, 3
PLAIN_AUTO, SUBJECT, SCREEN1, TRACKING = 7, 8, 9, 10
WHITE, GREEN = 0x0103, 0x0102    # shown, colour 3 / 2

# (row, column, stock, new)
EDITS = (
    # AF-S: subject and tracking boxes white while AF is idle or has no result yet
    (AF_S + IDLE, SUBJECT, 0x0100, WHITE), (AF_S + IDLE, TRACKING, 0x0100, WHITE),
    (AF_S + WORKING, SUBJECT, 0x0100, WHITE), (AF_S + WORKING, SCREEN1, 0x0100, WHITE),
    (AF_S + WORKING, TRACKING, 0x0100, WHITE),
    # AF-C: the same while idle
    (AF_C + IDLE, SUBJECT, 0x0100, WHITE), (AF_C + IDLE, TRACKING, 0x0100, WHITE),
    # AF-C in focus: green (stock: colour 0 / 1). AF-C refocuses every cycle and
    # the result reads 0 between cycles; as stock does, that state looks like the
    # in-focus one so the box does not flicker.
    (AF_C + WORKING, SUBJECT, 0x0100, GREEN), (AF_C + WORKING, SCREEN1, 0x0100, GREEN),
    (AF_C + WORKING, TRACKING, 0x0100, GREEN),
    (AF_C + IN_FOCUS, PLAIN_AUTO, 0x0101, GREEN),
    (AF_C + IN_FOCUS, SUBJECT, 0x0100, GREEN), (AF_C + IN_FOCUS, SCREEN1, 0x0100, GREEN),
    (AF_C + IN_FOCUS, TRACKING, 0x0100, GREEN),
    # Movie (AF-F; camera log AF000161: focus mode 4, state code 10 while not
    # half-pressed): the subject box was yellow (colour 0); white like the photo
    # boxes. In focus stays green (0x0102), not in focus red, as stock.
    (AF_F + IDLE, SUBJECT, 0x0100, WHITE), (AF_F + IDLE, TRACKING, 0x0100, WHITE),
    (AF_F + WORKING, SUBJECT, 0x0100, WHITE), (AF_F + WORKING, SCREEN1, 0x0100, WHITE),
    (AF_F + WORKING, TRACKING, 0x0100, WHITE),
    # Movie AF-F focuses all the time without a half-press, so the subject box
    # turned green / red on its own; white in every AF-F state (v44). A
    # half-press in movie mode switches to the AF-S rows (white / green / red).
    (AF_F + IN_FOCUS, SUBJECT, 0x0102, WHITE), (AF_F + 4, SUBJECT, 0x0204, WHITE),
    # PR 36 review (camera): the subject / tracking boxes flashed yellow at the
    # start of a half-press before turning green / red. The special state (+1)
    # of every mode still had the stock colour 5 (0x0105) in columns 8..10;
    # white like the idle state.
    (AF_S + SPECIAL, SUBJECT, 0x0105, WHITE), (AF_S + SPECIAL, SCREEN1, 0x0105, WHITE),
    (AF_S + SPECIAL, TRACKING, 0x0105, WHITE),
    (AF_C + SPECIAL, SUBJECT, 0x0105, WHITE), (AF_C + SPECIAL, SCREEN1, 0x0105, WHITE),
    (AF_C + SPECIAL, TRACKING, 0x0105, WHITE),
    (AF_F + SPECIAL, SUBJECT, 0x0105, WHITE), (AF_F + SPECIAL, SCREEN1, 0x0105, WHITE),
    (AF_F + SPECIAL, TRACKING, 0x0105, WHITE),
    # PR 36 review (camera, AF-A): the subject / tracking boxes were yellow (colour 0 / 5)
    # because only AF-S, AF-C and AF-F rows were edited. 0x1039C930 sends AF-A to rows
    # 15..19 (byte +5 = 1) or 20..24 (byte +5 = 2). Rows 15..19 have the AF-S layout (in
    # focus is already green) and follow the AF-S rule; rows 20..24 have the AF-C layout
    # (in focus is colour 0) and follow the AF-C rule, working and in focus both green so
    # the box does not flicker between AF cycles. Not in focus stays the stock red.
    (AF_A_S + IDLE, SUBJECT, 0x0100, WHITE), (AF_A_S + IDLE, TRACKING, 0x0100, WHITE),
    (AF_A_S + SPECIAL, SUBJECT, 0x0105, WHITE), (AF_A_S + SPECIAL, SCREEN1, 0x0105, WHITE),
    (AF_A_S + SPECIAL, TRACKING, 0x0105, WHITE),
    (AF_A_S + WORKING, SUBJECT, 0x0100, WHITE), (AF_A_S + WORKING, SCREEN1, 0x0100, WHITE),
    (AF_A_S + WORKING, TRACKING, 0x0100, WHITE),
    (AF_A_C + IDLE, SUBJECT, 0x0100, WHITE), (AF_A_C + IDLE, TRACKING, 0x0100, WHITE),
    (AF_A_C + SPECIAL, SUBJECT, 0x0105, WHITE), (AF_A_C + SPECIAL, SCREEN1, 0x0105, WHITE),
    (AF_A_C + SPECIAL, TRACKING, 0x0105, WHITE),
    (AF_A_C + WORKING, SUBJECT, 0x0100, GREEN), (AF_A_C + WORKING, SCREEN1, 0x0100, GREEN),
    (AF_A_C + WORKING, TRACKING, 0x0100, GREEN),
    (AF_A_C + IN_FOCUS, SUBJECT, 0x0100, GREEN), (AF_A_C + IN_FOCUS, SCREEN1, 0x0100, GREEN),
    (AF_A_C + IN_FOCUS, TRACKING, 0x0100, GREEN),
)
# v42 kept the AF-C subject box (column 8) at its stock colour while half-pressed
# (with colour 2 its eye-selection arrows looked jagged, v41); v44 restores green
# at the user's request.
# not in focus is already red (0x0204) in both modes for these columns




def edited_table(stock):
    table = bytearray(stock)
    for row, column, before, after in EDITS:
        at = (row * COLUMNS + column) * 2
        if struct.unpack_from('<H', table, at)[0] != before:
            raise ValueError(f'Unexpected AF frame style at row {row} column {column}')
        struct.pack_into('<H', table, at, after)
    return bytes(table)
