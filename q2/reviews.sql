-- A decision applies only to the imported reference on this entry.
CREATE TABLE reviewed_transfers (
    entry_id INTEGER PRIMARY KEY REFERENCES transfer_references(entry_id)
) STRICT;
