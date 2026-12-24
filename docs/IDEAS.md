# Feature ideas

Suggestions, not plans. Nothing here is built. All of it stays on the Mac and within computer use.
Effort is relative: **S** is a small change, **M** touches several parts, **L** needs new models or long testing.

## Start with these

### 1. Say a menu command without naming the menu (S)
"Export as PDF" or "show the ruler", in any app. LayaDive can already read every menu, so it only has to search
them all when nothing on screen matches. This adds hundreds of commands per app for little work.

### 2. Your own commands (M)
"When I say *start work*, open VS Code on the left and Chrome on the right." Saved as a list of ordinary steps you can
read and edit. Every step still goes through the same safety rules, so a routine can't do more than you could by saying it.

### 3. Russian as well as English (L)
You could switch languages mid-day without changing a setting. The speech model in use now knows only English. It needs a
multilingual one, which is likely slower or larger, Russian wording rules, and a test of how well Laya decides in Russian.
**Measure first:** if speech recognition no longer fits in the 0.5 s goal, it should be a setting.

## Everyday comfort

| Idea | Example | Effort |
|---|---|---|
| Repeat and correct | "again", "no, the second one", "I meant Telegram" | M |
| "What can I say?" | a short list for the app in front | S |
| Window layouts | "save this layout as writing", "writing layout" | M |
| Find files by name or date | "open the PDF I downloaded yesterday" | M |
| Sound devices | "use the headset", "switch to the speakers" | S |
| Restart and shut down | always asks first; refused today | S |
| Move a window to another desktop | "send this to the next desktop" (macOS offers no official way, so it may be fragile) | M |

## Writing by voice

- **Dictation mode (M).** "Start dictating", then talk normally with "new line", "scratch that" and "stop dictating".
  Today each phrase needs its own "type …".
- **Your words (S).** A list of names and terms it keeps mishearing, used both for recognition and for matching.

## Getting better at understanding you

- **Learn from corrections (L).** Keep the commands it got wrong, on this Mac and only if you switch it on, and use them
  the next time Laya is trained. This probably helps accuracy most, but it means storing what you said.
- **Icons without names (L).** A small local vision model that recognises "the gear" when an app gives its buttons no names.
  "Show numbers" covers this today, and a vision model would cost memory and time on an M2.

## Safety

- **Recent actions (S).** A list in the menu of what it did and when, kept only until you quit. Useful if something
  unexpected happens.
- **Apps it may never touch (S).** Your own additions to the off-limits list, such as a banking app. Settings could only
  add to the list, never shorten it.
- **Pause for an hour (S).** For calls and screen sharing.

## Better left out

- **Commands from a phone or over the network.** Today there is no way in from outside, which is its strongest protection.
- **Hands-free without a taught voice.** Any video or visitor could control the Mac.
- **Settings that switch off the safety questions.** Any program able to edit the file could switch them off too.
