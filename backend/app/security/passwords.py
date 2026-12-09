def validate_password(pw: str, min_len: int = 10) -> None:
    if len(pw) < min_len:
        raise ValueError(f"Le mot de passe doit contenir au moins {min_len} caractères")
    if not any(c.isalpha() for c in pw) or all(c.isalpha() for c in pw):
        raise ValueError("Le mot de passe doit mélanger lettres et chiffres/symboles")
    if len(set(pw)) < 5:
        raise ValueError("Mot de passe trop répétitif")
