using UnrealBuildTool;

public class EconomicCookToolEditor : ModuleRules
{
	public EconomicCookToolEditor(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
		PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine", "Slate", "SlateCore" });
		PrivateDependencyModuleNames.AddRange(new string[] {
			"InputCore", "UnrealEd", "ToolMenus", "ContentBrowser", "AssetRegistry", "Projects", "EditorStyle", "Json", "JsonUtilities"
		});
	}
}
