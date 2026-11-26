"""Alpha300 persistence components.

The modules in this package import only pymongo so that an import cannot run
QUANTAXIS QIFI/WebServer initialisation (which writes MongoDB indexes).
"""
