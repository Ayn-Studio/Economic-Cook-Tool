#include "SCuissonWindow.h"
#include "Widgets/Layout/SScrollBox.h"
#include "Widgets/Layout/SSplitter.h"
#include "Widgets/Layout/SBorder.h"
#include "Widgets/Input/SButton.h"
#include "Widgets/Input/SCheckBox.h"
#include "Widgets/Text/STextBlock.h"
#include "Misc/Paths.h"
#include "Misc/FileHelper.h"
#include "Misc/App.h"
#include "HAL/PlatformFileManager.h"
#include "Dom/JsonObject.h"
#include "Dom/JsonValue.h"
#include "Serialization/JsonSerializer.h"
#include "Serialization/JsonWriter.h"
#include "Editor.h"
#include "Engine/World.h"
#include "ContentBrowserModule.h"
#include "IContentBrowserSingleton.h"
#include "AssetRegistry/AssetData.h"

#include "HAL/IConsoleManager.h"
#include "Framework/Application/SlateApplication.h"
#include "ImageUtils.h"
#define LOCTEXT_NAMESPACE "EconomicCookTool"

static TWeakPtr<SCuissonWindow> Fenetre;
TSharedPtr<SCuissonWindow> SCuissonWindow::Actif() { return Fenetre.Pin(); }

static FAutoConsoleCommand CmdCuire(TEXT("EconomicCook.Cuire"), TEXT("Lance Cuire dans la fenetre ouverte"),
	FConsoleCommandDelegate::CreateLambda([]() { if (auto W = SCuissonWindow::Actif()) { W->LancerDepuisConsole(TEXT("cuire")); } }));
static FAutoConsoleCommand CmdAnalyser(TEXT("EconomicCook.Analyser"), TEXT("Lance Analyser dans la fenetre ouverte"),
	FConsoleCommandDelegate::CreateLambda([]() { if (auto W = SCuissonWindow::Actif()) { W->LancerDepuisConsole(TEXT("analyser")); } }));

static FAutoConsoleCommand CmdCapture(TEXT("EconomicCook.Capture"), TEXT("EconomicCook.Capture <fichier.png> : capture Slate de la fenetre"),
	FConsoleCommandWithArgsDelegate::CreateLambda([](const TArray<FString>& Args) { if (auto W = SCuissonWindow::Actif()) { if (Args.Num() > 0) { W->CapturerDansFichier(Args[0]); } } }));

static FString CheminConfig() { return FPaths::ConvertRelativePathToFull(FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("EconomicCookTool/config.json"))); }

static FString Joindre(const TSharedPtr<FJsonObject>& J, const TCHAR* Cle, const TCHAR* Sep)
{
	const TArray<TSharedPtr<FJsonValue>>* A = nullptr;
	FString Out;
	if (J->TryGetArrayField(Cle, A)) { for (const auto& V : *A) { if (!Out.IsEmpty()) { Out += Sep; } Out += V->AsString(); } }
	return Out;
}

void SCuissonWindow::ChargerDerniereConfig()
{
	FString Texte;
	if (!FFileHelper::LoadFileToString(Texte, *CheminConfig())) { return; }
	TSharedPtr<FJsonObject> J;
	if (!FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Texte), J) || !J.IsValid()) { return; }
	auto Txt = [&](const TCHAR* Cle, const TSharedPtr<SEditableTextBox>& T) { FString V; if (J->TryGetStringField(Cle, V) && !V.IsEmpty()) { T->SetText(FText::FromString(V)); } };
	Txt(TEXT("uproject"), TxtProjet); Txt(TEXT("lua"), TxtLua); Txt(TEXT("ancien_pack"), TxtAncienPack); Txt(TEXT("sortie"), TxtSortie);
	Txt(TEXT("assets_toml_reference"), TxtReference); Txt(TEXT("en_ligne"), TxtEnLigne);
	Txt(TEXT("travail"), TxtTravail); Txt(TEXT("nom_pack"), TxtNomPack); Txt(TEXT("copie_legere"), TxtCopie);
	TxtPacksAssets->SetText(FText::FromString(Joindre(J, TEXT("packs_assets"), TEXT(";"))));
	TxtDossiers->SetText(FText::FromString(Joindre(J, TEXT("dossiers_pack"), TEXT(";"))));
	TxtMoteurInclus->SetText(FText::FromString(Joindre(J, TEXT("moteur_inclus"), TEXT(";"))));
	TxtCartes->SetText(FText::FromString(Joindre(J, TEXT("maps"), TEXT("\n"))));
	const TSharedPtr<FJsonObject>* LB = nullptr;
	if (J->TryGetObjectField(TEXT("liste_blanche"), LB)) { TxtListeBlanche->SetText(FText::FromString(Joindre(*LB, TEXT("paquets"), TEXT("\n")))); }
	J->TryGetBoolField(TEXT("plugin"), bPlugin);
	J->TryGetBoolField(TEXT("sans_ddc_materiaux"), bSansDdcMateriaux);
	J->TryGetBoolField(TEXT("superposer"), bSuperposer);
}

bool SCuissonWindow::CapturerDansFichier(const FString& Chemin)
{
	TArray<FColor> Pixels;
	FIntVector Taille;
	if (!FSlateApplication::Get().TakeScreenshot(AsShared(), Pixels, Taille) || Taille.X <= 0 || Taille.Y <= 0) { return false; }
	for (FColor& P : Pixels) { P.A = 255; }
	TArray64<uint8> Png;
	FImageUtils::PNGCompressImageArray(Taille.X, Taille.Y, TArrayView64<const FColor>(Pixels.GetData(), Pixels.Num()), Png);
	return FFileHelper::SaveArrayToFile(Png, *Chemin);
}

void SCuissonWindow::SauverJournal() const
{
	FFileHelper::SaveStringToFile(Journal, *FPaths::ConvertRelativePathToFull(FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("EconomicCookTool/journal.txt"))), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
}

TSharedRef<SWidget> SCuissonWindow::Ligne(const FString& Titre, const TSharedPtr<SEditableTextBox>& T, const FString& Aide)
{
	return SNew(SVerticalBox)
		+ SVerticalBox::Slot().AutoHeight().Padding(0, 4, 0, 0)[SNew(STextBlock).Text(FText::FromString(Titre))]
		+ SVerticalBox::Slot().AutoHeight()[T.ToSharedRef()]
		+ SVerticalBox::Slot().AutoHeight()[SNew(STextBlock).Text(FText::FromString(Aide)).ColorAndOpacity(FSlateColor::UseSubduedForeground())];
}

void SCuissonWindow::Construct(const FArguments& InArgs)
{
	RacinePlugin = InArgs._RacinePlugin;
	const FString Defaut = FPaths::ConvertRelativePathToFull(FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("EconomicCook")));
	TxtProjet = SNew(SEditableTextBox).Text(FText::FromString(FPaths::ConvertRelativePathToFull(FPaths::GetProjectFilePath())));
	TxtTravail = SNew(SEditableTextBox).Text(FText::FromString(Defaut + TEXT("/travail")));
	TxtSortie = SNew(SEditableTextBox).Text(FText::FromString(Defaut + TEXT("/sortie")));
	TxtNomPack = SNew(SEditableTextBox).Text(FText::FromString(TEXT("ma-map")));
	TxtDossiers = SNew(SEditableTextBox).Text(FText::FromString(TEXT("")));
	TxtMoteurInclus = SNew(SEditableTextBox);
	TxtLua = SNew(SEditableTextBox);
	TxtPacksAssets = SNew(SEditableTextBox);
	TxtAncienPack = SNew(SEditableTextBox);
	TxtReference = SNew(SEditableTextBox);
	TxtEnLigne = SNew(SEditableTextBox);
	TxtCopie = SNew(SEditableTextBox);
	TxtCartes = SNew(SMultiLineEditableTextBox).AutoWrapText(false);
	TxtListeBlanche = SNew(SMultiLineEditableTextBox).AutoWrapText(false);
	TxtJournal = SNew(SMultiLineEditableTextBox).IsReadOnly(true).AutoWrapText(false);

	ChargerDerniereConfig();
	Fenetre = SharedThis(this);

	ChildSlot
	[
		SNew(SSplitter).Orientation(Orient_Horizontal)
		+ SSplitter::Slot().Value(0.5f)
		[
			SNew(SScrollBox)
			+ SScrollBox::Slot().Padding(8)
			[
				SNew(SVerticalBox)
				+ SVerticalBox::Slot().AutoHeight()[Ligne(TEXT("Projet (.uproject)"), TxtProjet, TEXT("Par défaut le projet ouvert."))]
				+ SVerticalBox::Slot().AutoHeight()[SNew(STextBlock).Text(FText::FromString(TEXT("Maps à cuire (un chemin de paquet par ligne)")))]
				+ SVerticalBox::Slot().AutoHeight().MaxHeight(90)[TxtCartes.ToSharedRef()]
				+ SVerticalBox::Slot().AutoHeight()[SNew(SButton).Text(FText::FromString(TEXT("Ajouter la carte ouverte"))).OnClicked(this, &SCuissonWindow::OnAjouterCarteOuverte)]
				+ SVerticalBox::Slot().AutoHeight().Padding(0, 8, 0, 0)[SNew(STextBlock).Text(FText::FromString(TEXT("Liste blanche : assets ou dossiers à cuire en plus")))]
				+ SVerticalBox::Slot().AutoHeight().MaxHeight(110)[TxtListeBlanche.ToSharedRef()]
				+ SVerticalBox::Slot().AutoHeight()[SNew(SButton).Text(FText::FromString(TEXT("Ajouter la sélection du Content Browser"))).OnClicked(this, &SCuissonWindow::OnAjouterSelection)]
				+ SVerticalBox::Slot().AutoHeight()[Ligne(TEXT("Dossier Lua (Packages/ d'un serveur nanos, facultatif)"), TxtLua, TEXT("Les clés pack::Asset trouvées sont ajoutées d'office."))]
				+ SVerticalBox::Slot().AutoHeight()[Ligne(TEXT("Dossiers Assets de serveurs (séparés par ;)"), TxtPacksAssets, TEXT("Sert à résoudre les clés du Lua par les Assets.toml."))]
				+ SVerticalBox::Slot().AutoHeight()[Ligne(TEXT("Ancien pack cuit (facultatif)"), TxtAncienPack, TEXT("Reprend en-tête et clés, compare les shaders ; jamais modifié."))]
				+ SVerticalBox::Slot().AutoHeight()[Ligne(TEXT("Assets.toml de référence (facultatif, sans pack cuit)"), TxtReference, TEXT("Ex. copie de l'Assets.toml en ligne : ses clés sont reprises si leur fichier est cuit."))]
				+ SVerticalBox::Slot().AutoHeight().Padding(0, 4)
				[
					SNew(SCheckBox).IsChecked_Lambda([this]() { return bSuperposer ? ECheckBoxState::Checked : ECheckBoxState::Unchecked; })
					.OnCheckStateChanged_Lambda([this](ECheckBoxState S) { bSuperposer = (S == ECheckBoxState::Checked); })
					[SNew(STextBlock).Text(FText::FromString(TEXT("Superposer au pack en ligne (n'envoyer que ce qui change)")))]
				]
				+ SVerticalBox::Slot().AutoHeight()[Ligne(TEXT("Fichiers en ligne (superposition)"), TxtEnLigne, TEXT("Manifeste md5 (sortie de md5sum sur le serveur) ou dossier du pack en ligne."))]
				+ SVerticalBox::Slot().AutoHeight()[Ligne(TEXT("Plugins du moteur à embarquer (séparés par ;)"), TxtMoteurInclus, TEXT("Ex. Water;Landmass si la carte les utilise."))]
				+ SVerticalBox::Slot().AutoHeight()[Ligne(TEXT("Nom du nouveau pack"), TxtNomPack, TEXT("Écrit à côté, jamais par-dessus l'ancien."))]
				+ SVerticalBox::Slot().AutoHeight()[Ligne(TEXT("Dossiers du pack (unreal_folders, séparés par ;)"), TxtDossiers, TEXT("Ex. MonDossier. Vide = repris de l'ancien pack."))]
				+ SVerticalBox::Slot().AutoHeight().Padding(0, 4)
				[
					SNew(SCheckBox).IsChecked(ECheckBoxState::Checked).OnCheckStateChanged_Lambda([this](ECheckBoxState S) { bPlugin = (S == ECheckBoxState::Checked); })
					[SNew(STextBlock).Text(FText::FromString(TEXT("Le contenu est un plugin (is_plugin_content)")))]
				]
				+ SVerticalBox::Slot().AutoHeight()
				[
					SNew(SCheckBox).IsChecked(ECheckBoxState::Unchecked).OnCheckStateChanged_Lambda([this](ECheckBoxState S) { bSansDdcMateriaux = (S == ECheckBoxState::Checked); })
					[SNew(STextBlock).Text(FText::FromString(TEXT("Sans DDC des matériaux (après un renommage de masse)")))]
				]
				+ SVerticalBox::Slot().AutoHeight()[Ligne(TEXT("Dossier de sortie du pack"), TxtSortie, TEXT("Sur un disque avec de la place."))]
				+ SVerticalBox::Slot().AutoHeight()[Ligne(TEXT("Dossier de travail (cuissons intermédiaires)"), TxtTravail, TEXT("À supprimer après."))]
				+ SVerticalBox::Slot().AutoHeight()[Ligne(TEXT("Copie légère du projet (facultatif)"), TxtCopie, TEXT("Cuit dans une copie en jonctions, le projet n'est pas touché."))]
				+ SVerticalBox::Slot().AutoHeight().Padding(0, 10, 0, 0)
				[
					SNew(SHorizontalBox)
					+ SHorizontalBox::Slot().AutoWidth().Padding(0, 0, 8, 0)[SNew(SButton).Text(FText::FromString(TEXT("Analyser"))).OnClicked_Lambda([this]() { return OnLancer(TEXT("analyser")); })]
					+ SHorizontalBox::Slot().AutoWidth().Padding(0, 0, 8, 0)[SNew(SButton).Text(FText::FromString(TEXT("Cuire"))).OnClicked_Lambda([this]() { return OnLancer(TEXT("cuire")); })]
					+ SHorizontalBox::Slot().AutoWidth()[SNew(SButton).Text(FText::FromString(TEXT("Arrêter"))).OnClicked(this, &SCuissonWindow::OnArreter)]
				]
			]
		]
		+ SSplitter::Slot().Value(0.5f)
		[
			SNew(SBorder).Padding(8)
			[
				SNew(SVerticalBox)
				+ SVerticalBox::Slot().AutoHeight()[SNew(STextBlock).Text(FText::FromString(TEXT("Journal (taille estimée, alertes, avancement)")))]
				+ SVerticalBox::Slot().FillHeight(1.f)[TxtJournal.ToSharedRef()]
			]
		]
	];
}

SCuissonWindow::~SCuissonWindow()
{
	if (Proc.IsValid() && FPlatformProcess::IsProcRunning(Proc)) { FPlatformProcess::TerminateProc(Proc, true); }
	if (PipeRead || PipeWrite) { FPlatformProcess::ClosePipe(PipeRead, PipeWrite); }
}

TArray<FString> SCuissonWindow::Lignes(const TSharedPtr<SMultiLineEditableTextBox>& T)
{
	TArray<FString> Out;
	T->GetText().ToString().ParseIntoArrayLines(Out);
	for (FString& L : Out) { L.TrimStartAndEndInline(); }
	Out.RemoveAll([](const FString& L) { return L.IsEmpty(); });
	return Out;
}

void SCuissonWindow::AjouterLigne(const TSharedPtr<SMultiLineEditableTextBox>& T, const FString& L)
{
	TArray<FString> Ex = Lignes(T);
	if (!Ex.Contains(L)) { Ex.Add(L); }
	T->SetText(FText::FromString(FString::Join(Ex, TEXT("\n"))));
}

FReply SCuissonWindow::OnAjouterCarteOuverte()
{
	if (GEditor)
	{
		if (UWorld* W = GEditor->GetEditorWorldContext().World())
		{
			AjouterLigne(TxtCartes, W->GetOutermost()->GetName());
		}
	}
	return FReply::Handled();
}

FReply SCuissonWindow::OnAjouterSelection()
{
	FContentBrowserModule& CB = FModuleManager::LoadModuleChecked<FContentBrowserModule>("ContentBrowser");
	TArray<FAssetData> Assets;
	CB.Get().GetSelectedAssets(Assets);
	for (const FAssetData& A : Assets) { AjouterLigne(TxtListeBlanche, A.PackageName.ToString()); }
	TArray<FString> Dossiers;
	CB.Get().GetSelectedFolders(Dossiers);
	for (const FString& D : Dossiers) { AjouterLigne(TxtListeBlanche, D); }
	return FReply::Handled();
}

FString SCuissonWindow::Python() const
{
	const FString Embarque = FPaths::Combine(FPaths::EngineDir(), TEXT("Binaries/ThirdParty/Python3/Win64/python.exe"));
	return FPaths::FileExists(Embarque) ? Embarque : FString(TEXT("python"));
}

static TArray<TSharedPtr<FJsonValue>> VersJson(const TArray<FString>& L)
{
	TArray<TSharedPtr<FJsonValue>> Out;
	for (const FString& S : L) { Out.Add(MakeShared<FJsonValueString>(S)); }
	return Out;
}

FString SCuissonWindow::EcrireConfig() const
{
	auto Decouper = [](const FString& S) { TArray<FString> O; S.ParseIntoArray(O, TEXT(";")); for (FString& X : O) { X.TrimStartAndEndInline(); } O.RemoveAll([](const FString& X) { return X.IsEmpty(); }); return O; };
	TSharedPtr<FJsonObject> J = MakeShared<FJsonObject>();
	J->SetStringField(TEXT("uproject"), TxtProjet->GetText().ToString());
	J->SetStringField(TEXT("moteur"), FPaths::ConvertRelativePathToFull(FPaths::Combine(FPaths::EngineDir(), TEXT(".."))));
	J->SetArrayField(TEXT("maps"), VersJson(Lignes(TxtCartes)));
	TSharedPtr<FJsonObject> LB = MakeShared<FJsonObject>();
	LB->SetArrayField(TEXT("paquets"), VersJson(Lignes(TxtListeBlanche)));
	LB->SetArrayField(TEXT("dossiers"), TArray<TSharedPtr<FJsonValue>>());
	LB->SetStringField(TEXT("fichier"), TEXT(""));
	J->SetObjectField(TEXT("liste_blanche"), LB);
	J->SetStringField(TEXT("lua"), TxtLua->GetText().ToString());
	J->SetArrayField(TEXT("packs_assets"), VersJson(Decouper(TxtPacksAssets->GetText().ToString())));
	J->SetStringField(TEXT("ancien_pack"), TxtAncienPack->GetText().ToString());
	J->SetStringField(TEXT("assets_toml_reference"), TxtReference->GetText().ToString());
	J->SetBoolField(TEXT("superposer"), bSuperposer);
	J->SetStringField(TEXT("en_ligne"), TxtEnLigne->GetText().ToString());
	J->SetStringField(TEXT("sortie"), TxtSortie->GetText().ToString());
	J->SetStringField(TEXT("travail"), TxtTravail->GetText().ToString());
	J->SetStringField(TEXT("nom_pack"), TxtNomPack->GetText().ToString());
	J->SetArrayField(TEXT("dossiers_pack"), VersJson(Decouper(TxtDossiers->GetText().ToString())));
	J->SetArrayField(TEXT("moteur_inclus"), VersJson(Decouper(TxtMoteurInclus->GetText().ToString())));
	J->SetBoolField(TEXT("plugin"), bPlugin);
	J->SetBoolField(TEXT("sans_ddc_materiaux"), bSansDdcMateriaux);
	J->SetStringField(TEXT("copie_legere"), TxtCopie->GetText().ToString());
	FString Texte;
	TSharedRef<TJsonWriter<>> W = TJsonWriterFactory<>::Create(&Texte);
	FJsonSerializer::Serialize(J.ToSharedRef(), W);
	const FString Chemin = CheminConfig();
	FFileHelper::SaveStringToFile(Texte, *Chemin, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
	return Chemin;
}

void SCuissonWindow::AjouterJournal(const FString& S)
{
	Journal += S;
	if (Journal.Len() > 200000) { Journal = Journal.Right(150000); }
	TxtJournal->SetText(FText::FromString(Journal));
	{ int32 N = 0; for (TCHAR C : Journal) { if (C == TEXT('\n')) { ++N; } } TxtJournal->GoTo(FTextLocation(N, 0)); }
}

FReply SCuissonWindow::OnLancer(const FString& Action)
{
	if (Proc.IsValid() && FPlatformProcess::IsProcRunning(Proc)) { AjouterJournal(TEXT("Une commande tourne déjà.\n")); return FReply::Handled(); }
	if (Lignes(TxtCartes).Num() == 0) { AjouterJournal(TEXT("Ajoute au moins une carte.\n")); return FReply::Handled(); }
	const FString Cfg = EcrireConfig();
	const FString Script2 = FPaths::ConvertRelativePathToFull(FPaths::Combine(RacinePlugin, TEXT("Content/Python/cuisson_map.py")));
	const FString Args = FString::Printf(TEXT("-u \"%s\" %s --config \"%s\""), *Script2, *Action, *Cfg);
	if (PipeRead || PipeWrite) { FPlatformProcess::ClosePipe(PipeRead, PipeWrite); PipeRead = PipeWrite = nullptr; }
	FPlatformProcess::CreatePipe(PipeRead, PipeWrite);
	Journal.Empty();
	AjouterJournal(FString::Printf(TEXT("> %s %s\n"), *Python(), *Args));
	Proc = FPlatformProcess::CreateProc(*Python(), *Args, false, true, true, nullptr, 0, nullptr, PipeWrite, nullptr);
	if (!Proc.IsValid()) { AjouterJournal(TEXT("Impossible de lancer Python.\n")); }
	return FReply::Handled();
}

FReply SCuissonWindow::OnArreter()
{
	if (Proc.IsValid() && FPlatformProcess::IsProcRunning(Proc)) { FPlatformProcess::TerminateProc(Proc, true); AjouterJournal(TEXT("\n[arrêté]\n")); }
	return FReply::Handled();
}

void SCuissonWindow::Tick(const FGeometry& G, const double T, const float Dt)
{
	SCompoundWidget::Tick(G, T, Dt);
	if (PipeRead)
	{
		const FString S = FPlatformProcess::ReadPipe(PipeRead);
		if (!S.IsEmpty()) { AjouterJournal(S); }
		if (Proc.IsValid() && !FPlatformProcess::IsProcRunning(Proc))
		{
			int32 Code = 0; FPlatformProcess::GetProcReturnCode(Proc, &Code);
			AjouterJournal(FString::Printf(TEXT("\n[terminé, code %d]\n"), Code));
			SauverJournal();
			Proc.Reset();
		}
	}
}

#undef LOCTEXT_NAMESPACE
