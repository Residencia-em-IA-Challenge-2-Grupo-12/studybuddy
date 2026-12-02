-- Quando a linha (e o PDF) foi enviada ao Databricks. NULL: ainda falta sincronizar.
ALTER TABLE bronze.documentos_brutos ADD COLUMN IF NOT EXISTS sincronizado_em TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS documentos_brutos_sync_idx ON bronze.documentos_brutos (id) WHERE sincronizado_em IS NULL;
