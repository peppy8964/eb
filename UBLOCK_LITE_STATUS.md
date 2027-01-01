# uBlock Origin Lite provisioning status

The existing Chrome CDP startup is retained unchanged. Chrome no longer supports silent command-line installation of arbitrary extensions in current stable releases. This build adds profile-scoped installation-file detection and explicit missing-extension logging, but **does not install or activate uBlock Origin Lite**. An actual hands-free installer requires a supported, verified deployment mechanism; applying Chrome enterprise policies would affect Chrome outside Wiseman and is intentionally avoided.

No lesson, submission, or navigation code was changed.
