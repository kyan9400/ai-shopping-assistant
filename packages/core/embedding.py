"""Единое представление карточки для загрузчика и учебного каталога."""

from packages.core.runtime import MULTI, vector


def document(title: str, ram: int | None, grams: int | None, model: str) -> list[float]:
    text = "Ноутбук " + title
    if model == MULTI:
        if ram is not None:
            text += f". Оперативная память {ram} ГБ."
        if grams is not None:
            text += f" Вес {grams} г."
    return vector(text, model, timeout=45)
