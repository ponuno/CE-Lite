#!/usr/bin/env python3
"""Command names, arity and host support status.

Two different lists live here on purpose:

* ``ARITY`` is what the *parser* needs to split ``Foo a b`` into arguments.  It
  is used for commands whose argument count matters to the source reader; an
  entry here is a statement about the script language, not about our runtime.
* ``HOST_COMMANDS`` is what the C registry in ``platform/fnvload/script_host.c``
  implements.  ``test_commands.py`` checks the two lists against each other, so
  "the audit says it is covered" cannot drift away from the actual host.

A name in ``ARITY`` and not in ``HOST_COMMANDS`` is a command the game calls and
we cannot satisfy yet; the audit reports those separately instead of counting
them as covered.
"""
from __future__ import annotations

# Argument counts, from the shipped source and its compiled form.  Only commands
# where a wrong split would change the *structure* of a script need to be here;
# the parser falls back to structural splitting for anything else.
ARITY: dict[str, int] = {
    # Quest state.
    "setstage": 2,
    "getstage": 1,
    "getstagedone": 2,
    "setobjectivedisplayed": 3,
    "setobjectivecompleted": 3,
    "setobjectivefailed": 3,
    "getobjectivedisplayed": 2,
    "getobjectivecompleted": 2,
    "getobjectivefailed": 2,
    "startquest": 1,
    "stopquest": 1,
    "completequest": 1,
    "completeallobjectives": 1,
    "forceactivequest": 1,
    "isquestrunning": 1,
    "getquestrunning": 1,
    "getquestcompleted": 1,
    # Inventory.
    "additem": 2,
    "removeitem": 3,
    "removeallitems": 3,
    "getitemcount": 1,
    "equipitem": 1,
    "unequipitem": 1,
    "getequipped": 1,
    # References and actors.
    "enable": 1,
    "disable": 1,
    "moveto": 1,
    "movetomarker": 1,
    "kill": 1,
    "resurrect": 1,
    "getdead": 0,
    "getdistance": 1,
    "getpos": 1,
    "setpos": 2,
    "getangle": 1,
    "setangle": 2,
    "getlocked": 0,
    "unlock": 0,
    "lock": 1,
    "setopenstate": 1,
    "getopenstate": 0,
    "setrestrained": 1,
    "getrestrained": 0,
    "resetai": 0,
    "evp": 0,
    "setscale": 1,
    "getscale": 0,
    "getself": 0,
    "getactionref": 0,
    "isactionref": 1,
    "getisid": 1,
    "getincell": 1,
    "isincombat": 0,
    "setplayerteammate": 1,
    "getplayerteammate": 0,
    "setignorefriendlyhits": 1,
    "startcombat": 1,
    "startconversation": 2,
    "sayto": 2,
    "playsound": 1,
    "playidle": 1,
    "playgroup": 2,
    "markfordelete": 0,
    "getlinkedref": 0,
    # Factions and reputation.
    "setenemy": 4,
    "setally": 4,
    "setfriend": 4,
    "setneutral": 2,
    "removefromfaction": 1,
    "addtofaction": 2,
    "setcellownership": 1,
    "addreputation": 3,
    "setreputation": 3,
    "modreputation": 2,
    "getreputation": 2,
    "setfactionrank": 2,
    "getfactionrank": 1,
    # Actor values and health.
    "setav": 2,
    "setactorvalue": 2,
    "getav": 1,
    "getactorvalue": 1,
    "damageav": 2,
    "restoreav": 2,
    "forceactorvalue": 2,
    "gethealthpercentage": 0,
    "sethealthpercentage": 1,
    # Misc value functions used by quest conditions.
    "getrandompercent": 0,
    "getsecondspassed": 0,
    "gamehour": 0,
    "gamedayspassed": 0,
    "getcurrenttime": 0,
    "rewardxp": 1,
    "showmessage": 1,
    "messagebox": 1,
    "getbuttonpressed": 0,
    "getgamenumber": 0,
    "getquestdelay": 1,
    "setquestdelay": 2,
    "removeimageSpacemodifier": 1,
    "applyimagespacemodifier": 2,
}

# The C registry's supported set.  Keep in sync with script_host.c; the test
# reads the C file and fails on a mismatch.
HOST_COMMANDS: set[str] = {
    "SetStage", "GetStage", "GetStageDone",
    "SetObjectiveDisplayed", "SetObjectiveCompleted", "GetObjectiveDisplayed",
    "GetObjectiveCompleted", "StartQuest", "StopQuest", "CompleteQuest",
    "CompleteAllObjectives", "ForceActiveQuest", "IsQuestRunning",
    "GetQuestRunning", "GetQuestCompleted",
    "AddItem", "RemoveItem", "GetItemCount", "EquipItem",
    "Enable", "Disable", "MoveTo", "Kill", "GetDead",
    "SetEnemy", "SetAlly", "RemoveFromFaction", "SetCellOwnership", "Evp",
    "ResetAI", "RewardXP", "AddReputation", "SayTo", "ShowMessage",
    "SetRestrained", "GetRandomPercent", "GetSecondsPassed", "GetSelf",
    "GetActionRef", "IsActionRef", "GetIsID", "GetInCell", "IsInCombat",
    "SetPlayerTeammate", "GetPlayerTeammate", "SetIgnoreFriendlyHits",
    "StartCombat", "StartConversation", "SetOpenState", "SetAV", "GetAV",
    "GetActorValue", "SetActorValue", "MarkForDelete",
    "GetLinkedRef", "PlayGroup", "PlayIdle", "GetCurrentTime",
    "AddScriptPackage", "RemoveScriptPackage", "ApplyImageSpaceModifier",
    "RemoveImageSpaceModifier", "GameHour", "GameDaysPassed",
    "Unlock", "GetLocked", "SetQuestDelay",
}


def arity(name: str) -> int | None:
    return ARITY.get(name.lower())
