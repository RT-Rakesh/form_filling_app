# Move Form Summary to Chat Panel

## Date
2025-07-24

## Request
After clicking "Select Form", the form summary (title, sections list, descriptions, field counts) should appear in the **Chat Panel** (right side) instead of the "Start a conversation" placeholder. Additionally, add a context upload hint message about lease documents and related paperwork.

## Changes Made

### 1. ChatPanel.tsx
- **New props**: `selectedForm`, `selectedLang`, `onStartFilling`, `onBackToCatalog`
- **Empty state replaced** with a three-way conditional:
  - **Form selected** → Form summary view with: back button, form title + lang/version, intro paragraph (section/field counts), numbered sections list with badges (optional, choose-one), context upload hint (blue info box about lease/rent documents), and "Start Filling" button
  - **No form selected** → Simple "Select a form from the left" message
  - **Messages exist** → Normal message list (unchanged)
- **Context upload `disabled`**: Changed from `disabled || isProcessing` to `(!selectedForm && disabled) || isProcessing` so context files can be uploaded on the summary screen before filling starts

### 2. LeftPanel.tsx
- **Removed** `import FormSummary from './FormSummary'`
- **Summary view simplified**: Only shows PdfViewer when PDF is loaded, or a loading spinner while fetching. FormSummary component is no longer rendered here (content moved to ChatPanel).

### 3. page.tsx
- **Renamed** `chatDisabled` → `chatInputDisabled` (text input stays disabled until filling, but panel is interactive for summary view)
- **Passed 4 new props** to ChatPanel: `selectedForm`, `selectedLang`, `onStartFilling`, `onBackToCatalog`

## Build Verification
`npx next build` → Compiled successfully in 1036.3ms, all static pages generated.
