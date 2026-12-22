"""Orchestration: one module per CLI command, plus the S2-S7 path every command shares (process_file).

A flow reads as a list of steps: it wires the domain rules to the sources and the storage and holds no rules
of its own.
"""
