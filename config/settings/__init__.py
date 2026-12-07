import os

# Determine which settings to use
environment = os.getenv('DJANGO_ENV', 'local')

if environment == 'production':
    from .production import *
else:
    from .local import *
