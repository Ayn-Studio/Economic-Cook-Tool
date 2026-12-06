#include "Modules/ModuleManager.h"
#include "ToolMenus.h"
#include "Framework/Docking/TabManager.h"
#include "Widgets/Docking/SDockTab.h"
#include "Interfaces/IPluginManager.h"
#include "SCuissonWindow.h"
#include "HAL/IConsoleManager.h"

#define LOCTEXT_NAMESPACE "EconomicCookTool"

static const FName CuissonTabName("EconomicCookToolTab");

static FAutoConsoleCommand CmdOuvrirCuisson(TEXT("EconomicCook.Ouvrir"), TEXT("Ouvre la fenetre Cuisson ciblee des maps"),
	FConsoleCommandDelegate::CreateLambda([]() { FGlobalTabmanager::Get()->TryInvokeTab(CuissonTabName); }));

class FEconomicCookToolEditorModule : public IModuleInterface
{
public:
	virtual void StartupModule() override
	{
		FGlobalTabmanager::Get()->RegisterNomadTabSpawner(CuissonTabName, FOnSpawnTab::CreateRaw(this, &FEconomicCookToolEditorModule::SpawnTab))
			.SetDisplayName(LOCTEXT("TabTitle", "Cuisson ciblée des maps"))
			.SetMenuType(ETabSpawnerMenuType::Hidden);
		UToolMenus::RegisterStartupCallback(FSimpleMulticastDelegate::FDelegate::CreateRaw(this, &FEconomicCookToolEditorModule::RegisterMenus));
	}

	virtual void ShutdownModule() override
	{
		UToolMenus::UnRegisterStartupCallback(this);
		UToolMenus::UnregisterOwner(this);
		FGlobalTabmanager::Get()->UnregisterNomadTabSpawner(CuissonTabName);
	}

private:
	void RegisterMenus()
	{
		FToolMenuOwnerScoped OwnerScoped(this);
		UToolMenu* Menu = UToolMenus::Get()->ExtendMenu("LevelEditor.MainMenu.Tools");
		FToolMenuSection& Section = Menu->FindOrAddSection("EconomicCook");
		Section.AddMenuEntry("EconomicCookToolOpen",
			LOCTEXT("MenuLabel", "Cuisson ciblée des maps"),
			LOCTEXT("MenuTip", "Cuire seulement ce que les maps utilisent et écrire un nouveau pack nanos"),
			FSlateIcon(),
			FUIAction(FExecuteAction::CreateLambda([]() { FGlobalTabmanager::Get()->TryInvokeTab(CuissonTabName); })));
	}

	TSharedRef<SDockTab> SpawnTab(const FSpawnTabArgs&)
	{
		TSharedPtr<IPlugin> Plugin = IPluginManager::Get().FindPlugin(TEXT("EconomicCookTool"));
		const FString Racine = Plugin.IsValid() ? Plugin->GetBaseDir() : FString();
		return SNew(SDockTab).TabRole(ETabRole::NomadTab)
			[
				SNew(SCuissonWindow).RacinePlugin(Racine)
			];
	}
};

IMPLEMENT_MODULE(FEconomicCookToolEditorModule, EconomicCookToolEditor)

#undef LOCTEXT_NAMESPACE
