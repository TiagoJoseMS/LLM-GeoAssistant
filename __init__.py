def classFactory(iface):
    from .ia_assistant_plugin import IAAssistantPlugin
    return IAAssistantPlugin(iface)