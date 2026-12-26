# Accessibility Statement — theStudio Console

Document number: TS-8.03
Document version: 2.3
Last updated: 2026-12-26
Status: Draft; accessibility review required  
Audience: Operators, users, accessibility reviewers, and legal reviewers

## 1. Commitment

theStudio aims to provide an operator experience that is usable with keyboard navigation, screen readers, reduced-motion preferences, and common browser zoom levels. This statement covers the console (web and desktop) and the documented operator workflows.

## 2. Current Accessibility Baseline

The current UI includes:
- semantic navigation landmarks in the console shell, and a link that skips to the page
- visible focus styles for every control
- reduced-motion handling in the global stylesheet
- progress and errors announced once, politely, where something changes; the many small state
  labels are plain text and stay quiet
- dialogs that take the focus, keep the Tab key inside while they cover the page, close with
  Escape, and give the focus back
- a dark color mode by default, with light or the Windows setting as a choice in Settings
- keyboard support for every step from an idea to the finished film

### What is tested automatically

The Playwright suite (`apps/mission-control/e2e/accessibility.spec.ts` and
`keyboard-film.spec.ts`) checks, with the studio's answers replaced by fixed ones:

| What | How |
|---|---|
| Every page, the page for a wrong address and the page for an unexpected fault | axe, light and dark |
| Every page while the studio does not answer, and while it has nothing to show | axe, light and dark |
| The guided tour, the command palette (also with no results), the shortcut sheet, the alerts and the question before a step | axe, light and dark |
| The first window and the starting window of the desktop app, also after a failed start | axe; these windows are dark only |
| A film from idea to approval without a mouse, with visible focus at every stop, and the focus back after a question and after a shot is closed | Tab, Enter, Space and arrow keys |
| Every page at 320 px, and in a 1280 px window at 200% zoom: nothing is cut off, and only tables scroll sideways | measured |
| Nothing keeps moving when the person asked for less motion | measured |

axe finds only a part of all possible problems.

## 3. Known Limitations

- **No person has tested the console with a screen reader yet.** What is written above about
  announcements comes from the code and automatic checks, not from listening to them.
- No person who depends on a keyboard, a magnifier or voice control has tested it either.
- Complex tables, such as the crew, keys and messages, need a check with a screen reader first.
- The dialogs of Windows itself (installer, file windows, notifications) are not checked.
- captions in masters come from the script's dialogue, timed per shot rather than to the audio; check them before publishing
- the screening player's keyboard controls depend on the browser's native video controls

## 4. Operator Responsibilities

Because theStudio is self-hosted, the operator is responsible for:
- deploying supported browser and OS combinations for end users
- maintaining any custom themes, branding, or downstream forks in an accessible way
- testing integrated auth and reverse-proxy layers for keyboard and screen-reader compatibility

## 5. Feedback

If you encounter an accessibility issue, document:
- the page or workflow affected
- the browser and OS used
- the assistive technology involved, if any
- the exact failure mode and reproduction steps

Security-sensitive accessibility issues should follow [`SECURITY.md`](../SECURITY.md). All other issues should be filed through the repository issue tracker or the operator’s internal support channel.

## 6. Improvement Process

Accessibility issues should be triaged alongside other release-blocking defects. Fixes should include:
- a reproducible test case
- verification in keyboard-only navigation
- regression coverage where practical

This statement should be reviewed whenever console navigation, design tokens, or major workflows change.
