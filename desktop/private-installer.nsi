Unicode true
!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"

!ifndef PROFILE_DIR
  !define PROFILE_DIR "$APPDATA\STock"
!endif
!ifndef REG_KEY
  !define REG_KEY "Software\STockDesktop"
!endif

Name "STock"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\STock"
InstallDirRegKey HKCU "${REG_KEY}" "InstallDir"
RequestExecutionLevel user
SetCompress off
ShowInstDetails show
VIProductVersion "1.0.5.0"
VIAddVersionKey /LANG=1033 "ProductName" "STock"
VIAddVersionKey /LANG=1033 "FileDescription" "STock installer with a user data snapshot"
VIAddVersionKey /LANG=1033 "FileVersion" "1.0.5"
VIAddVersionKey /LANG=1033 "LegalCopyright" "STock"
!define MUI_ICON "${ICON}"
!define MUI_WELCOMEPAGE_TEXT "此安装包包含真实用户数据，仅供授权接收者使用。$\r$\n$\r$\n首次安装或资料目录为空时会载入随包持仓。已有 STock 数据时，更新程序并保留本机持仓、配置和研究记录。安装前请完全退出 STock。"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_LANGUAGE "SimpChinese"

Var NoShortcuts
Function .onInit
  SetShellVarContext current
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "需要 64 位 Windows。" /SD IDOK
    Abort
  ${EndIf}
  StrCpy $NoShortcuts ""
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/NOSHORTCUTS" $1
  ${IfNot} ${Errors}
    StrCpy $NoShortcuts "/NOSHORTCUTS"
  ${EndIf}
FunctionEnd

Section "STock installation or upgrade"
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File /oname=STock-Base-Setup.exe "${BASE_INSTALLER}"
  DetailPrint "安装 STock 程序及完整离线模型..."
  install_retry:
  ClearErrors
  ExecWait '"$PLUGINSDIR\STock-Base-Setup.exe" /S $NoShortcuts /D=$INSTDIR' $0
  ${If} ${Errors}
    StrCpy $0 -1
  ${EndIf}
  ${If} $0 != 0
    IfSilent install_failed 0
    MessageBox MB_ICONEXCLAMATION|MB_RETRYCANCEL "程序尚未完整更新。请完全退出 STock（包括后台窗口），并确认安装目录可写，然后点击重试。本机持仓和研究数据保留。" IDRETRY install_retry
    install_failed:
    SetErrorLevel 1
    Abort
  ${EndIf}
  File "${RESTORE_SCRIPT}"
  File /r "${BUNDLE}\*"
  DetailPrint "检查本机资料并校验随包持仓，请稍候..."
  nsExec::ExecToLog '"$INSTDIR\resources\app\runtime\node.exe" "$PLUGINSDIR\restore-private-profile.cjs" "$PLUGINSDIR" "${PROFILE_DIR}" --preserve-existing'
  Pop $0
  ${If} $0 != 0
    MessageBox MB_ICONSTOP "资料检查或导入失败。请查看安装详情。" /SD IDOK
    SetErrorLevel 1
    Abort
  ${EndIf}
  SetErrorLevel 0
SectionEnd
