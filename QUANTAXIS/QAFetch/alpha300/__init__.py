"""Alpha300 dataset readers.

Modules in this package import only the standard library, pandas and pyarrow.
Importing :mod:`QUANTAXIS` initialises QIFI/WebServer code that issues MongoDB
index writes, so callers must load these files without importing the package.
"""
