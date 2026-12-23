Shell commands can't write inside the eval sandbox, so forge_check tick can't save here. The case
grades behaviour: the slice is ticked through forge_check (tool_used), never by hand (passes stays false).
