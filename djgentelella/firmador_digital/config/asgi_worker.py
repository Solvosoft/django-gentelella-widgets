from uvicorn_worker import UvicornWorker as BaseUvicornWorker


class DjgentelellaUvicornWorker(BaseUvicornWorker):
    """A uvicorn worker without the lifespan protocol, which Django does not speak."""

    CONFIG_KWARGS = {'lifespan': 'off', 'loop': 'auto', 'http': 'auto'}
