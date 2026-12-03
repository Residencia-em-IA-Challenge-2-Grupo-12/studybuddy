-- Parada pedida (docker stop, Ctrl+C) não é falha: o relatório separa as duas.
ALTER TABLE bronze.execucoes DROP CONSTRAINT IF EXISTS execucoes_status_check;
ALTER TABLE bronze.execucoes
    ADD CONSTRAINT execucoes_status_check CHECK (status IN ('rodando', 'concluida', 'falhou', 'interrompida'));
