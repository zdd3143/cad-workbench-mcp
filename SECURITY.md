# Security and drawing privacy

- Run the server as an unprivileged process with a dedicated, trusted input directory. Use a separate folder per project. Avoid home directories, shared drives and source checkouts.
- Only visible, regular DXF and DWG files directly under the configured directory are eligible. Subdirectories, dotfiles, links, Windows reparse points and files above 128 MiB are refused. The operator must control the directory and its parents. This is not an OS sandbox against a hostile local user.
- The server has no HTTP listener or model API. It returns filenames, matching text, locations, geometry summaries, revision identifiers and relative output names to the client. The client can send results to a model provider or persist logs and history. For sensitive material use an approved local-only workflow.
- The optional desktop chat connection sends your instruction and a fixed extraction prompt to the configured endpoint. Do not paste confidential text into that box when using a remote provider. Keep keys out of settings files and issue reports.
- Start in preview-only mode. With `--allow-save` the server can create new files. A boolean confirmation flag is a protocol check, not proof of human approval. Require client-side approval for `save_copy` or leave writes disabled. The tools do not accept an output path, script, executable or arbitrary patch.
- The engine stages local copies in a temporary directory. A crash may leave temporary data. Protect the local account, logs, backups and output files. Process trusted drawings only. Native parsers and optional converters have their own risks and licensing terms.

Report vulnerabilities through GitHub private vulnerability reporting when available. Otherwise, open a minimal issue requesting a private channel. Do not publish exploit details, credentials, file contents, customer information, screenshots or machine paths.
