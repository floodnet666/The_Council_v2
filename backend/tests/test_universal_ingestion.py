import pytest
import polars as pl
import tempfile
import os
from engines.data_engine import DataEngine

def test_universal_header_normalization():
    """
    Testa se o DataEngine normaliza automaticamente colunas caóticas com espaços,
    parênteses, barras e símbolos, permitindo a execução imediata de SQL limpo.
    """
    engine = DataEngine()
    
    # Criar um CSV temporário caótico
    chaotic_csv_content = (
        'Invoice/Item Number,Category Name,Item Description,Sale (Dollars),EBITDA % [2025]\n'
        'INV-001,VODKA FLAVORED,Uv Blue Raspberry Vodka Mini,14.68,12.5\n'
        'INV-002,IMPORTED CORDIALS,Sabe Premiom Sake Double Barrel,134.94,18.2\n'
    )
    
    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as f:
        f.write(chaotic_csv_content)
        temp_path = f.name
        
    try:
        success = engine.load_data(temp_path)
        assert success is True
        
        headers = engine.df.collect_schema().names()
        
        # Esperado: cabeçalhos normalizados e limpos
        expected_headers = [
            'invoice_item_number',
            'category_name',
            'item_description',
            'sale_dollars',
            'ebitda_2025'
        ]
        assert headers == expected_headers, f"Esperado {expected_headers}, obtido {headers}"
        
        # Testar execução SQL sem aspas sobre cabeçalhos normalizados
        sql_query = "SELECT category_name, SUM(sale_dollars) AS total_sales FROM data GROUP BY category_name"
        res = engine.execute_sql(sql_query)
        
        assert "error" not in res, f"Erro SQL inesperado: {res.get('error')}"
        assert len(res["data"]) == 2
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
