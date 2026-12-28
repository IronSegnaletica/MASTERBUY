"""Chi può fare cosa: le viste riservate rispondono 403 agli altri."""
from functools import wraps

from flask import abort
from flask_login import current_user


def commercialista_required(view_func):
    """Solo l'amministratore: aziende."""
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_commercialista:
            abort(403)
        return view_func(*args, **kwargs)
    return wrapped


def gestione_utenti_required(view_func):
    """Direzione e amministratore. Su chi, lo decide User.puo_gestire."""
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.gestisce_utenti:
            abort(403)
        return view_func(*args, **kwargs)
    return wrapped
