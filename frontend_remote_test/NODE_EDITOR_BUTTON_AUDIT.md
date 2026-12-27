# Node Editor Button Audit

Date: 2026-12-25
Scope: frontend_remote_test/INVENTORY.csv, page=node_editor.html (79 rows)
Environment: local SASES 8001, real Chromium/Chrome, temporary graphs only

## Static inventory

- Inventory rows: 79
- Static structure found: 79
- Missing: 0

This proves the IDs/labels still exist in static HTML/JS. It does not by itself prove dynamic behavior.

## Dynamic coverage

Passed with temporary graphs and cleanup:

- Core toolbar: chatToggle, agiHelp, zoomOut, zoomIn, fitView, marqueeToggle, editorMore, saveGraph
- Floating panels: miniPin, miniClose, chatPin, chatClose
- More menu: versions, add, agi, undo, redo, quote, save
- Versions modal: open/refresh/close
- Inspector: config save, close
- Run confirmation: cancel and go click paths
- Repair flow: repairClose, repairGo, repairApply, repairCancel
- Run prompt: runPromptClose, runPromptGo
- Media panels: mediaPin, mediaClose (after image preview fix)
- Music: musicEdit, musicPlay, musicStop, musicSave, musicClose
- Scans: instScan, deviceScan, midiScan (MIDI permission granted)
- Layers: imageLayers, layerPreviewBtn, layerUndo, layerSave, layerClose
- File chooser triggers: insp-media-pick, layerAddFile, attach-image, import, import-pack

## Fixed defects

1. More menu `connect` called a non-existent `#connectMode` button. Fixed by toggling connect mode directly when the button is absent.
2. Image node preview returned 404. Backend `/node-graphs/media/preview` allowed audio/video/STL but omitted PNG/JPEG/WebP/GIF/BMP. Fixed by adding image extensions.

## Hidden by design

`.secondary-action` is intentionally hidden. Therefore these are present but not visible by design:

- depthToggle
- minimapToggle
- manualToggle

## Blocked / not blindly executed

- mediaPin/mediaClose before a real image result existed
- midiScan without browser MIDI permission
- repairApply without a real AI repair suggestion
- cdkGo while CDK is closed
- publish / unpublish / delete-graph / audit / AI delivery
- file upload execution (file chooser opening was verified; no file was selected)

## Inventory drift

The old inventory expects `data-more=records`; current code uses `data-more=history`. The visible label remains `记录`.

The current more menu has 21 buttons. Four are not in the old 79-row inventory:

- 审核
- AI 交付
- 取消发布
- 删除整图

These should be added in the next inventory revision; the existing 79 rows were not silently rewritten.

## Known test artifacts (not product bugs)

- versionsRefresh click race before the panel finished rendering
- layerClose clicked after layerSave had already closed the editor
- repair test produced expected HTTP 400 / graph has no conversation because the temporary capability was intentionally invalid

## Next

- Update INVENTORY.csv to the current control set and mark PASS / BLOCKED / REQUIRES_FIXTURE.
- Complete remaining failure/AI/approval paths with explicit fixtures.
- Then proceed to P2 Wisdom Space visibility/edit regression.

## Inventory update (follow-up)

- INVENTORY.csv now has 83 node_editor rows.
- openWisdom/newGraph: NOT_APPLICABLE (CSS secondary-action / hidden).
- voiceBtn: BLOCKED in headless browser (microphone not-allowed).
- attach image/file choosers: PASS.
- bottom more menu: PASS.
- musicAddTrack: PASS (1 -> 2 tracks).

## Import execution (follow-up)

- `/node-graphs/{uid}/export` and `/export-pack` generated real files.
- Browser More -> import imported `.sasesgraph` as a new graph.
- Browser More -> import-pack imported `.sasespack` as a new graph.
- Returned graph UIDs were recorded and deleted after test.
- console error: 0
- Inventory status for import and import-pack changed to PASS.

## Export execution (follow-up)

- Browser More -> export downloaded a valid `.sasesgraph` JSON with graph and source_graph_uid.
- Browser More -> export-pack downloaded a valid `.sasespack` ZIP containing `manifest.json` and `graph.json`.
- Temp graph was deleted.
- console error: 0
- Inventory status for export and export-pack changed to PASS.
