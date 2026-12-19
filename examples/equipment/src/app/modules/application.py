"""Assembly for a derived project that enables the optional equipment example."""

from app.extensions import BusinessApp

from .equipment.module import module as equipment

application = BusinessApp(modules=(equipment,))
