# Changelog

## 0.3.20b9

December 1, 2026 · CC BY-NC 4.0 · Python 3.11+

- Send ordered local images in one `LLMAgent.prompt()` or `chat()` request with `image_paths` and a compatible vision model. The custom provider supports one image per request.
- Match records before or after an event with an elapsed-time limit, explicit tie-breaking, ranked candidates and match reports.
- Organize document downloads into folders from DataFrame columns with `folder_cols`. Configure renewable service-account authentication by prefix with `Auth.client_credentials_from_env()`.
- Track SQL extraction progress and inspect batch outcomes. PostgreSQL reads use database cursors directly.

## Upgrade note

Code using `LLMAgent.describe_python_file()` must be updated before upgrading. Single-image prompts continue to accept `image_path`.
