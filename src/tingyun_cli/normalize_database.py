"""Keep action rankings and SQL-text rankings separate: the capture has no join key."""
from .runtime_sources import DB_KEYS, POOL_KEYS


def pick(row, keys):
    return {k: row[k] for k in keys if k in row}


def database_row(variant, row, parent):
    wire = pick(parent, DB_KEYS)
    if variant == "components":
        wire.update(componentType="Database", dataType="COMP",
                    **pick(row, ("componentSubtype", "componentName")))
        return "database_component", wire, row.get("componentName")
    if any(str(row[k]) != str(wire[k]) for k in ("bizSystemId", "componentSubtype", "componentName") if k in row):
        raise ValueError
    if variant == "actions":
        wire.update(pick(row, ("actionId", "actionType", "applicationId")))
        return "database_sql", wire, row.get("actionName")
    if variant == "analysis":
        wire.update(dataType="OP", **pick(row, ("opName",)))
        return "database_sql", wire, row.get("opName")
    if variant == "samples":
        if any(str(row[k]) != str(parent[k]) for k in ("actionId", "actionType")):
            raise ValueError
        wire.update(pick(row, ("actionId", "actionType", "actionGuid", "actionTimestamp")))
        return "database_sample", wire, row.get("actionGuid")
    if variant == "list":
        wire.update(pick(row, POOL_KEYS))
        return "database_pool", wire, row.get("databaseName")
    if variant == "operations":
        return "database_operation", dict(wire, dataType="OP"), row.get("opType")
    return "database_error", wire, None


def database_attributes(variant, row):
    if variant == "errors":
        return row
    return pick(row, ("componentName componentSubtype respTime maxExecTime throught count errorRate "
                      "errorCount traceCount totalResptime actionName execTime slowCount respTimeMicro "
                      "actionTimestamp opName opType avgRespTime successCount currentUsed currentIdle "
                      "avgTime maxActive minIdle maxIdle framework databaseName pools").split())
