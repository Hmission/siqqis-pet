"""
OneTake Database Module.

统一存储桥：通过 StorageBridge 访问 PostgreSQL（主）/ JSON（只读模板）。

Usage:
    from database.storage_bridge import storage
    
    data = storage.load_workflow("id")
    storage.save_workflow("id", data)
    storage.health_check()
"""
