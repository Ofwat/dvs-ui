"""Waitress factory for the production/local Docker image."""


def application():
    from app import app

    return app.server
