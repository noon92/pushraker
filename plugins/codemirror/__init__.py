# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""CodeMirror (https://codemirror.net, MIT: LICENSE.txt), the text editor of
the notification editor: line numbers, colours for Jinja and autocomplete.
A stripped-down build of it, with only what that editor needs.

Nothing here runs on the printer: pushraker.codemirror hands SCRIPT to the
settings page, which runs in the user's browser. SCRIPT and LICENSE.txt are
made by codemirror/build.sh, in Pushraker's repository."""

SCRIPT = "pushraker-codemirror.js"
