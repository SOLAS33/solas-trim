# Changelog

## 0.2.0, 30 November 2026

- Large zip archives (Zip64): archives over 4 GB, files inside them over 4 GB, and over 65,535 entries, including password-protected ones. The owner's first real test, a 20 GB archive, was refused by 0.1.
- Files are copied in 8 MB chunks, so an archive of any size needs very little memory.
- Checks free space for the new copy before starting, and says how much is needed.
- The new archive is read back in full and every file's packed bytes are compared with the original's by checksum, not only the list of names and sizes.
- Data descriptors (written by streaming zip tools) are sized from where the next entry starts, so they come across exactly.
- Progress in MB while writing and while checking; Stop leaves the original untouched.
- 22 automated checks, including 66,000-entry Zip64 archives (plain and AES-encrypted), Zip64 data descriptors, and a real 4.4 GB archive (run on request).

## 0.1.0, 30 November 2026

- First release: finds paths over a target percentage of the Windows 260-character limit (90% by default).
- Suggests shorter folder names: tidy, drop little words, abbreviate, then trim, using the gentlest change that fits.
- Hand edits, "keep as is", a list of long paths before and after, rename with journal and undo.
- Zip files, including password-protected (ZipCrypto and AES) zips: folders are renamed inside the archive without the password, with the files' bytes copied unchanged, the result checked, and the original kept as a backup.
- 17 automated checks, including paths over 260 characters on disk and a real AES-encrypted zip opened with its password after renaming.
