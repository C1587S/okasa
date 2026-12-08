"""Package version. Kept in one place for the wheel and for `okasa --version`."""

__version__ = "1.0.0"

#: Newest version of the spec schema this build reads. It changes only when the contract changes.
SCHEMA_VERSION = "0.6"
#: Version a new document gets when it uses no field newer than this one.
BASE_SCHEMA_VERSION = "0.3"
