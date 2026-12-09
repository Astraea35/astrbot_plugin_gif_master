# Deployment Notes

This release adds a plugin page and a separate fallback asset set. It does not
replace the interactive frames already installed in `resource/`.

## Before upgrading

1. Record the currently loaded plugin version.
2. Back up the complete installed plugin directory, or at minimum back up these
   paths together with the plugin configuration:
   - `resource/petpet_hand.png`
   - `resource/shoot_frames/`
   - `resource/behead_frames/`
   - `resource/do_frames/`
   - `resource/lash_frames/`
3. Verify that each backed-up frame directory contains the expected PNG files.

## Install

1. Stop or disable the plugin through AstrBot.
2. Install the release package. The package deliberately excludes the historical
   runtime frame files above.
3. If the installer replaces the whole plugin directory, restore the backed-up
   `resource/` paths before starting the plugin.
4. Reload only this plugin.
5. Open **GIF 模板与指令** and confirm resource counts show **本机** rather than
   **兜底** for the five installed interactive templates.

Opening the page issues one read-only GET and does not execute an image or video
conversion. Video commands require a working FFmpeg with `-fps_mode` support.

## Roll back

Restore the complete plugin directory backup and reload the plugin. Keep the
existing `resource/` directories in place when restoring code-only changes.
