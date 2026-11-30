# Solas Trim

Finds every path that is too long for Windows, or close to it, and suggests shorter folder names to bring them back under the limit. Works on folders and on zip files, including password-protected and very large (over 4 GB) zips.

Free and open source (MIT). Windows 10 and 11. One `.exe`, no install. A sister tool of Solas Rubric (renames files by rules) and Solas Marshal (sorts videos into folders).

## Why

Windows has a 260-character limit on a whole path, such as `D:\Shared\Projects\...\report.pdf`. Past that limit:
- files won't open, copy, move, back up or delete;
- OneDrive and SharePoint won't sync them;
- zip files won't extract.

Deep folder trees with long, descriptive names reach it quickly.

## How it works

1. **Choose what to check:** a folder, or a `.zip` file.
   - For a zip, the length counts from where it will be extracted. By default that's a folder named after the zip, next to it, which is what Windows' *Extract All* does.
2. **Set the target.** Paths over **90% of the 260 limit** (234 characters) are flagged and shortened. You can change the percentage.
3. **Check the plan.**
   - Each folder to rename is shown with its new name, the characters it saves, and how many long paths it helps.
   - Type over any new name to choose your own, or keep a folder as it is.
   - The long paths are listed with their length now and after.
4. **Rename.** Then History can undo the whole run.

**File names are never changed.** Only folders are renamed. The folder you chose, and anything above it, are never renamed. If a file's own name is too long on its own, that path is listed with the reason, for you to deal with by hand.

## How names are shortened

Each folder gets the gentlest change that brings its paths within the target. The steps, mildest first:

| Step | Example |
|---|---|
| Tidy | `Big   Folder__Name` → `Big Folder_Name` |
| Drop little words | `Minutes of the Board and Staff` → `Minutes Board Staff` |
| Abbreviate | `Engineering Department Documents` → `Eng Dept Docs` (about 160 common words, and the months and days) |
| Trim | cut back at a word boundary, keeping a year, date or number at the end: `Quarterly Accounts Review 2024-03` → `Quarterly 2024-03` |

**How the steps are chosen:**
- The longest names on the longest paths are shortened first.
- Afterwards, any folder that didn't need shortening gets its original name back, or a gentler version of it.
- No new name is ever shorter than the "shortest folder name" setting (8 characters by default).

## Zip files

A zip can have its folders renamed without being unpacked, and **password-protected zips work without the password**:
- **Why no password is needed:** a zip stores its file and folder names unlocked, even when the files are encrypted (ZipCrypto or AES).
- **What happens:** the zip is written again with the new names, and every file's packed, encrypted bytes are copied across unchanged.
- **The check:** the new zip is read back in full: every entry's name, CRC and sizes, and every file's packed bytes compared with the original's by checksum. Only then is the original renamed to `name (before Solas Trim).zip` and the new one put in its place.
- **Undo:** puts the original back.

**Large zips:** archives over 4 GB, files over 4 GB and archives with over 65,535 entries (Zip64) are supported.
- Files are copied in chunks, so memory use stays small whatever the size.
- The drive needs free space for a second copy while it works; this is checked before anything starts.
- A 20 GB archive takes several minutes to write and then to check, with progress shown in MB. Stop leaves the original untouched.

**Not supported yet:**
- zips that encrypt their list of names too;
- archives split over several files;
- `.7z` and `.rar`.

## Safety

- **Nothing changes until you say so.** Scanning only reads, and nothing is renamed until you've ticked "I've checked the new folder names" and pressed Rename.
- **No collisions.** No folder is given a name already used in the same folder, either by a file or by another folder, now or after the rename.
- **Nothing is overwritten.** Each rename is checked again just before it happens. Folders are renamed deepest first, so every path is still the original one when its turn comes.
- **Long paths are handled.** It works with paths already over 260 characters, using Windows' long-path form internally.
- **Every rename can be undone.** Each one is written to a journal as it happens, and History undoes any run.

Settings and journals live in `%APPDATA%\Solas Trim`. Nothing leaves the computer.

## Build

```powershell
python -m pip install --user pyinstaller
.\build.ps1            # runs the tests, then makes dist\SolasTrim.exe
```

- **Run from source:** `python -m solas_trim`.
- **Tests:** `python tests\test_trim.py`. The AES-zip test runs when `pyzipper` is installed, and is skipped otherwise.
