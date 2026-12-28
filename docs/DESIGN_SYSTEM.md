# Console Design System

Document number: TS-1.13
Document version: 1.3
Last updated: 2026-12-28
Status: Canonical
Audience: Anyone changing the console's look or words

How theStudio's console looks and speaks. It follows Windows 11 (Fluent) guidance in
theStudio's own blue, so the desktop app sits naturally beside other Windows apps and is not
mistaken for theFactory's violet console.

## Principles

1. **The Producer is the way in.** A production starts with one box, "What do you want to
   make?", and every later step is explained by the Producer, with the next button beside it.
2. **One thing to do at a time.** A page has one accent button for its main step. Everything
   else is a standard button.
3. **Plain words.** Say what happened and what to do. No page shows the studio's own codes
   (role ids, key slots, service names, states) unless **Settings, Appearance, Show technical
   names** is on. `app/lib/names.ts` turns a code into its name, and `<TechnicalName>` shows the
   code beside it for support. What is stored and sent stays the code.
4. **Dark first, light as a choice.** The console opens dark. Every color is defined for both
   modes, and both are tested.

## Tokens

`assets/design-tokens/tokens.css` is the source; `tokens.json` holds the same values for other
tools. `npm run tokens:sync` copies the CSS into the console, and `npm run dev` runs it first.
Component styles use tokens, never their own color values.

| Group | Tokens | Use |
|---|---|---|
| Surfaces | `--ts-bg`, `--ts-layer`, `--ts-surface`, `--ts-elevated` | Window and navigation, page, card, inset area |
| Text | `--ts-ink`, `--ts-ink-muted`, `--ts-ink-dim` | Main, supporting, least important |
| Accent | `--ts-accent`, `--ts-on-accent`, `--ts-accent-text`, `--ts-accent-soft` | Main button and selection, text on it, links, selected background |
| Status | `--ts-success`, `--ts-warning`, `--ts-danger`, `--ts-info`, each with `-bg` | State only, never decoration |
| Lines | `--ts-border`, `--ts-border-strong`, `--ts-border-input` | Card edge, control edge, input underline |
| Depth | `--ts-shadow-card`, `--ts-shadow-flyout`, `--ts-smoke` | Cards, menus and dialogs, the dimmed page behind a dialog |

The accent is `#0067c0` in light mode and `#4cc2ff` in dark mode, the default Windows blues.
Text and its background keep a contrast of at least 4.5 to 1.

### Styles

`app/globals.css` imports the style files in a fixed order; a later file may override an
earlier one, so the order matters.

| File in `app/styles/` | Holds |
|---|---|
| `shell.css` | Page frame, navigation, header and footer |
| `panels-and-forms.css` | Cards, buttons, fields, focus rings, technical names |
| `status.css` | Badges, messages, empty states, metrics |
| `lists-and-tables.css` | Lists, tables, less motion, narrow windows |
| `notices-and-log.css` | Alert bell, protocol bus graph, activity log |
| `overlays.css` | Guided tour, command palette, desktop title bar |
| `page-details.css` | Details of single pages |
| `productions.css` | The production and screening pages |
| `film-editing.css` | The look and cast, the storyboard and the timeline of a cut |

### Color mode

Each color is `light-dark(light, dark)`. The console is dark by default, whatever
Windows uses. **Settings, Appearance** can change it to light or to the Windows setting; the choice is kept in this browser or desktop app and
is applied before the first paint (`app/lib/theme.ts`).

## Type

Segoe UI Variable, which Windows 11 includes, then Segoe UI, then Inter elsewhere. Code and ids
use Cascadia Code, then JetBrains Mono.

| Style | Size | Weight | Use |
|---|---|---|---|
| Title | 28px | 600 | Page title and the idea box |
| Subtitle | 18 to 20px | 600 | Card title |
| Body | 14px | 400 | Everything else |
| Conversation | 15px | 400 | The Producer and the person |
| Caption | 12px | 400 | Labels and dates; nothing is smaller |

Sentence case everywhere, buttons and titles included. No all-capitals labels.

## Shape and layout

- Corners: 4px on controls, 8px on cards, dialogs and menus. Status badges are pills.
- Spacing comes in steps of 4px. Items in a card are 12px apart.
- Navigation is on the left with an icon and a short label. The page is a raised layer beside
  it, and the open page is marked with an accent bar.
- Cards are not nested more than one level.
- Below 1100px the production page becomes one column, conversation first.

## Components

| Component | File | Notes |
|---|---|---|
| Idea box | `app/components/idea-composer.tsx` | On Home and Productions. Names the production from the idea |
| Producer conversation | `app/(shell)/productions/detail/producer-chat.tsx` | Enter sends, Shift+Enter adds a line. Words return to the box if a turn fails |
| Question card | same file | Options as radio buttons, the suggested one picked, and a box for another answer |
| Producer update | `producer-update.tsx` in the same folder | After the brief is locked: where things are, and the next button |
| Stage bar | `stage-bar.tsx` in the same folder | Brief, Script, Shoot, Screen, Delivered |
| Card | `app/components/panel.tsx` | Title, optional description and actions |
| Status badge, message, empty state | `app/components/status.tsx` | Color always comes with words |
| Dialog focus | `app/lib/use-dialog-focus.ts` | For a dialog that covers the page: focus in, Tab stays inside, focus back |
| Icons | `app/components/icons.tsx` | 20px line icons in the text color. No emoji |

## How the Producer talks

The Producer took over from theFactory's PM agent and keeps what worked there: it welcomes the
person, reacts to the idea, asks few questions and always suggests an answer.

- Two to four plain sentences. React to the idea, say what went into the brief, mention a
  trade-off when there is one.
- One or two questions at a time. Each is a choice that changes the video, with two to four
  options, a suggestion and a line on what it affects.
- "You decide the rest" is always there.
- Never ask what the person already answered. Never show field names or codes.
- Money is said plainly: about how much, for how many shots, and what the cap does.

The model's rules are in `build_producer_prompt`
(`services/orchestrator/orchestrator/studio/producer.py`). The fixed messages after the brief is
locked are in `app/lib/producer.ts`.

## Checks

- `npm run lint` and `npm test` in `apps/mission-control`.
- `npm run test:e2e` runs axe on every page and dialog in light and dark mode, and makes a film
  with the keyboard alone. No violations are allowed.
- Look at each changed page in both modes and at a narrow width.

## Sources

- [Typography in Windows](https://learn.microsoft.com/windows/apps/design/signature-experiences/typography)
- [Color in Windows](https://learn.microsoft.com/windows/apps/design/signature-experiences/color)
- [Geometry in Windows](https://learn.microsoft.com/windows/apps/design/signature-experiences/geometry)
- [Layering and elevation](https://learn.microsoft.com/windows/apps/design/signature-experiences/layering)
