from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = 'core'
    verbose_name = 'Vận hành GoXe'

    def ready(self):
        from . import checks  # noqa: F401  (registers system checks)
