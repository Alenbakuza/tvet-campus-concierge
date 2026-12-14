"""Post-process sqlacodegen output into column-only models (see shared/models docstring)."""

import re
import sys

src = open(sys.argv[1]).read()
schema = sys.argv[2]
blocks = re.split(r"(?=^class )", src, flags=re.M)
out = []
for b in blocks[1:]:
    if b.startswith("class Base"):
        continue
    m = re.search(r"'schema': '(\w+)'", b)
    if not m or m.group(1) != schema:
        continue
    lines = b.splitlines()
    res, i = [], 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("__table_args__ = ("):
            j = i
            while lines[j].strip() != ")":
                j += 1
            res.append(f"    __table_args__ = {{'schema': '{schema}'}}")
            i = j + 1
            continue
        if "relationship(" in line:
            i += 1
            continue
        res.append(line)
        i += 1
    text_ = "\n".join(res).rstrip()
    text_ = text_.replace(
        "mapped_column(Uuid, primary_key=True, server_default=text('gen_random_uuid()'))",
        "mapped_column(Uuid, primary_key=True, default=new_id)",
    )
    if "row_version: Mapped[int]" in text_:
        text_ += "\n\n    __mapper_args__ = {'version_id_col': row_version, 'eager_defaults': True}"
    text_ = text_.replace("Mapped[Optional[object]]", "Mapped[Optional[Any]]").replace("Mapped[object]", "Mapped[Any]")
    out.append(text_ + "\n")

header = f'''"""SQLAlchemy models for the `{schema}` schema.

Generated from the migrated database with sqlacodegen and post-processed by gen_models_post.py
(`make models`). Constraints and indexes live in the migrations, which are the source of truth, so the
models carry columns only. Optimistic locking (section 8.2) uses row_version as the version column.
Do not edit by hand: change the migration, migrate, and regenerate.
"""
# ruff: noqa: E501, UP045, UP007, F401, I001
from __future__ import annotations

import datetime
import decimal
import uuid
from typing import Any, Optional

from pgvector.sqlalchemy.vector import VECTOR
from sqlalchemy import BigInteger, Boolean, Date, DateTime, Integer, LargeBinary, Numeric, SmallInteger, Text, Time, Uuid, text
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from concierge.shared.db import Base
from concierge.shared.ids import new_id

'''
print(header + "\n\n".join(out))
