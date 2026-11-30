# Changelog

## 0.1.0, 30 November 2026

- First release: finds paths over a target percentage of the Windows 260-character limit (90% by default).
- Suggests shorter folder names: tidy, drop little words, abbreviate, then trim, using the gentlest change that fits.
- Hand edits, "keep as is", a list of long paths before and after, rename with journal and undo.
- Zip files, including password-protected (ZipCrypto and AES) zips: folders are renamed inside the archive without the password, with the files' bytes copied unchanged, the result checked, and the original kept as a backup.
- 17 automated checks, including paths over 260 characters on disk and a real AES-encrypted zip opened with its password after renaming.
