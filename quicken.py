"""Compatibility entry point for the Quicken backup reader."""

from q2.quicken import BackupError, export, main, migration_checks, open_backup, summary

__all__ = ["BackupError", "export", "main", "migration_checks", "open_backup", "summary"]

if __name__ == "__main__":
    main()
