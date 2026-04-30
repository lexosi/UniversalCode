# UniversalCode — Project Tree

Generated on 2026-04-30.

```text
├── docs
├── tests
│   ├── __init__.py
│   ├── _app_helpers.py
│   ├── test_skeleton.py
│   ├── application
│   │   ├── __init__.py
│   │   ├── test_apply_diff.py
│   │   └── test_execute_ai_command.py
│   └── tui
│       ├── __init__.py
│       ├── test_diff_view.py
│       └── test_file_tree_panel.py
└── universalcode
    ├── __init__.py
    ├── adapters
    │   ├── __init__.py
    │   ├── filesystem
    │   │   ├── __init__.py
    │   │   └── local_fs_adapter.py
    │   ├── llm
    │   │   ├── __init__.py
    │   │   ├── claude_adapter.py
    │   │   └── deepseek_adapter.py
    │   ├── storage
    │   │   ├── __init__.py
    │   │   ├── migrations.py
    │   │   └── sqlite_adapter.py
    │   ├── stub_adapters.py
    │   └── terminal
    │       ├── __init__.py
    │       ├── conpty_adapter.py
    │       └── elevated_shell_host.py
    ├── application
    │   ├── __init__.py
    │   ├── apply_diff.py
    │   ├── bridge_to_chat.py
    │   ├── execute_ai_command.py
    │   ├── load_project_context.py
    │   ├── security
    │   │   ├── __init__.py
    │   │   └── confirm.py
    │   ├── send_message.py
    │   └── tool_extractor.py
    ├── domain
    │   ├── __init__.py
    │   ├── chat.py
    │   ├── diff.py
    │   ├── file_tree.py
    │   ├── terminal.py
    │   └── tool.py
    ├── infrastructure
    │   ├── __init__.py
    │   ├── config.py
    │   ├── di.py
    │   └── logging.py
    ├── ports
    │   ├── __init__.py
    │   ├── filesystem_port.py
    │   ├── llm_port.py
    │   ├── secrets_port.py
    │   ├── storage_port.py
    │   └── terminal_port.py
    └── tui
        ├── __init__.py
        ├── app.py
        ├── screens
        │   ├── __init__.py
        │   └── help_modal.py
        ├── styles.tcss
        └── widgets
            ├── __init__.py
            ├── confirmation_modal.py
            ├── diff_view.py
            ├── file_tree_panel.py
            ├── history_panel.py
            ├── selectable_rich_log.py
            └── terminal_panel.py
```
