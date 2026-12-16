# AI Chemistry Console design

This file guides agents that change the Console UI. Use [PRODUCT.md](PRODUCT.md) for product scope and [system design](docs/system-design.en.md) for responsibilities.
The dashboard lets humans operate, calibrate, inspect, and stop equipment. Agent Connect exposes separate controls for agent connections and testing.

## Sources

Use the implemented styles as the source for exact colors, spacing, sizes, and breakpoints.

| Concern | Source |
| --- | --- |
| Shared tokens, fonts, header, status, and Stop | [shell.css](src/orchestrator/web/static/console/shell.css) |
| Theme selection and language | [theme.js](src/orchestrator/web/static/console/theme.js), [shell.js](src/orchestrator/web/static/console/shell.js) |
| Workspace layout and behavior | [Console assets](src/orchestrator/web/static/console/), [workspace modules](src/orchestrator/web/workspaces/) |
| Shared camera tiles | [cameras.css](src/orchestrator/web/static/console/cameras.css), [cameras.js](src/orchestrator/web/static/console/cameras.js) |
| Chip records | [passport.css](src/orchestrator/web/static/passport.css), [passport.js](src/orchestrator/web/static/passport.js) |

Use the shared `--lc-*` CSS variables. Workspace aliases must refer to those variables.
Scope workspace rules under `#ws-<id>`. Keep shared component rules in their existing component files.
Do not maintain a separate copy of CSS values in this document.

## Visual direction

Use warm neutral surfaces, rounded cards, clear controls, and restrained color. Let grouping and spacing explain the page.
Use fills and dividers within cards. Avoid decorative borders and extra shadows.

- Support light and dark themes. Light mode uses warm paper surfaces. Dark mode uses warm dark surfaces with readable text.
- Use blue for primary actions, selection, active controls, focus, links, and information states. Do not use it as decoration.
- Reserve solid red controls for **STOP ALL MOTION** and **Stop heat and gas**. Use soft red fills for device stops.
- Use red text for faults and errors, amber for warnings, and green for confirmed ready or completed states.
- Keep camera frames on dark media backgrounds in both themes. Give overlays enough contrast against the image.
- Use the shared theme tokens for foregrounds and backgrounds together. Do not assume that text on blue is white.

### Quiet panels

Do not add small gray text to explain a control, a reading, or a state. It makes the panel busy and the operator stops reading it.
Decide for each piece of text: if it is important, make it loud. If it is not important, hide it.

- Loud text uses the normal text color or a status tone (red, amber, green) at the normal size. Use a soft tone fill when the text must stand out.
- Show a condition only while it is true. For example, show **Feedback stale** or a triggered limit switch, and hide the line while feedback is normal.
- Put help for a control in its `title` tooltip. Put diagnostics (raw encoder values, channels, ages) in a tooltip or in the activity log.
- Remove fixed configuration notes that never change during operation.
- Field labels, units beside readings, and chart axis labels are not explanations. Keep them, in the normal text color for labels.



Design for a laptop beside the equipment. Keep the layout usable when the window becomes narrow.
Place frequent controls near the camera or readings that show their effects. Preserve useful camera space without pushing controls out of reach.
Allow cards, headers, and control rows to wrap or stack. Keep labels readable in both languages.

- Keep the shell navigation, control indicator, device status, and **STOP ALL MOTION** available across operating workspaces.
- Keep Stop results and notices below the header. Use `--lc-top` for offsets below the sticky header.
- Group controls by device and task. Put occasional setup tools and diagnostics in expandable sections.
- Keep **Operate** and **Calibration** separate in Sample Transfer. The microscope panel uses **Operation** and **Calibration**.
- Keep Agent Connect **Connections** separate from **Testing**. Keep connection status, grants, warnings, and Stop clear across both tabs.
- Keep the chip passport separate and read-only. It shows recorded evidence and has no equipment controls or Stop button.

Do not impose an old column ratio or camera order on every workspace. Use the current workspace structure and its task.

## Controls, state, and results

Keep device control explicit. Show the current holder and whether this page controls the device.
An agent connection starts as an observer. Show an operator grant separately from connection status and device leases.
Connecting an agent or granting control must not start equipment.

- Keep every Stop enabled and at full opacity. Stop needs no lease or operator grant and asks for no confirmation.
- Keep device stops beside their controls. Make the global motion Stop visually prominent.
- Show each Stop target's result. Do not imply that all equipment stopped from a request acknowledgement.
- Show a completed Stop in green only when its phase is **Done**. Keep pending, unconfirmed, and unknown results explicit.
- Pair every status color with a word. A dot alone does not identify a state.
- Show alarm IDs, descriptions, and recovery guidance together near the affected device controls.
- Mark stale readings and missing feedback. Remove the previous success tone when a reading becomes stale.
- Keep simulated values visibly separate from live readings. Preserve the **DEMO** indication.
- Distinguish command acceptance, command completion, and completion of the physical process. A furnace sequence can continue after its command completes.
- Keep disabled primary controls and unavailable selections neutral. Show unavailable choices without implying that the operator can select them.

Do not add confirmation steps to routine actions. Preserve existing confirmations where the action requires them.
An existing confirmation takes focus when it opens. Escape or Cancel closes it and returns focus to its opening control.

## Keyboard, focus, and motion

Keep the keyboard enable control and speed control more prominent than the key legend.
Show the current key mapping near its controls. Highlight held keys and Hold buttons immediately for the duration of the input.
Keep a held Hold button at full opacity while its axis is busy.
Preserve input release and cancellation when focus or visibility changes.

Use visible focus outlines on interactive elements. Keep tabs, forms, and expandable sections usable with a keyboard.
Use short transitions only to show interaction. Remove transitions and motion effects when `prefers-reduced-motion` requests reduced motion.

## Text and assets

Prioritize the English UI. Use short labels and direct verbs. Keep Chinese translations simple and let both languages fit the same layout.
Use Simplified Technical English for English text and the `jianming-zhongwen` skill for Chinese text.
Do not expose implementation details unless they help the operator decide what to do.

Use the font stack in `shell.css`. Keep the existing `WuLab Sans SC` family and `static/console/wulab-sans-sc-*.woff2` asset paths.
Missing Chinese characters can use system fallbacks. Do not rebuild fonts solely for new translations unless the user requests it.
Serve new UI assets locally where possible. Fonts and the core dashboard assets are local.
The current Twin workspace loads Three.js from a CDN and needs browser internet access. See the [Twin guide](docs/dashboard.en.md#twin-workspace).
Do not describe the entire dashboard as offline-capable until that dependency is removed and checked.

Use weight and spacing to establish text hierarchy. Keep units beside their readings.
Use `font-variant-numeric: tabular-nums` and fixed or minimum cell widths for device numbers so updates do not shift the layout.

## Appearance changes

Use the local preview to inspect appearance changes. Inspect the changed views in both themes and languages at relevant window widths.
Reuse [console_shots.py](scripts/console_shots.py) for a focused browser review with 2 to 4 screenshots.
Inspect the affected controls, status, Stop visibility, and text wrapping. Deploy appearance changes to Olares only when the user requests it.
