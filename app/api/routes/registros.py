from fastapi import APIRouter, HTTPException
from loguru import logger

from app.repositories import registro as repository
from app.schemas.registro import RegistroCreate, RegistroResponse

router = APIRouter(prefix="/registros", tags=["Registros"])


def validar_titulo(registro: RegistroCreate):
    # Requisito 5: Código 400 (Bad Request) para regra de negócio inválida
    if not registro.titulo.strip():
        raise HTTPException(status_code=400, detail="O título não pode estar em branco.")


@router.post("", response_model=RegistroResponse, status_code=201)
def criar_registro(registro: RegistroCreate):
    validar_titulo(registro)
    try:
        novo = repository.criar(registro)
        logger.info("Registro {} criado", novo["id"])
        return novo
    except Exception as e:
        logger.error("Falha ao criar registro: {}", e)
        # Requisito 5: Código 500 (Internal Server Error)
        raise HTTPException(status_code=500, detail=f"Erro interno no banco de dados: {str(e)}")


@router.get("", response_model=list[RegistroResponse], status_code=200)
def listar_registros():
    return repository.listar()


@router.get("/{registro_id}", response_model=RegistroResponse, status_code=200)
def buscar_registro(registro_id: int):
    registro = repository.buscar_por_id(registro_id)
    if registro is None:
        # Requisito 5: Código 404 (Not Found)
        raise HTTPException(status_code=404, detail="Registro não encontrado.")
    return registro


@router.put("/{registro_id}", response_model=RegistroResponse, status_code=200)
def atualizar_registro(registro_id: int, registro: RegistroCreate):
    validar_titulo(registro)
    if repository.buscar_por_id(registro_id) is None:
        raise HTTPException(status_code=404, detail="Registro não encontrado para atualização.")
    try:
        atualizado = repository.atualizar(registro_id, registro)
        logger.info("Registro {} atualizado", registro_id)
        return atualizado
    except Exception as e:
        logger.error("Falha ao atualizar registro {}: {}", registro_id, e)
        raise HTTPException(status_code=500, detail=f"Erro interno: {str(e)}")


@router.delete("/{registro_id}", status_code=200)
def deletar_registro(registro_id: int):
    if repository.buscar_por_id(registro_id) is None:
        raise HTTPException(status_code=404, detail="Registro não encontrado para exclusão.")
    repository.deletar(registro_id)
    logger.info("Registro {} removido", registro_id)
    return {"mensagem": "Registro removido com sucesso."}
