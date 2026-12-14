# SPDX-License-Identifier: GPL-3.0-or-later
"""Native session guards for manual 2D project actions."""

def _in_model(ctx,document):
    return (getattr(ctx,'active_layout','Model')=='Model'
            and getattr(document,'active_layout',None) is None
            and getattr(document,'edit_block',None) is None
            and getattr(ctx.host,'_block_session',None) is None)


def _busy(host):
    tools=getattr(host,'tools',None)
    if tools is not None and (getattr(tools,'tool',None) is not None
            or getattr(tools,'_grip_drag',None) is not None
            or (callable(getattr(tools,'active',None)) and tools.active())):return True
    return any(getattr(host,k,None) is not None for k in
        ('_save_worker','_regen_worker','_autosave_worker','_open_thread','_vp_live_worker','_vp_gesture'))

