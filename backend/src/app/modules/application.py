"""Edit this declaration when adding or replacing a business module."""

from app.extensions import BusinessApp

from .demo.module import module as demo

application = BusinessApp(modules=(demo,))
