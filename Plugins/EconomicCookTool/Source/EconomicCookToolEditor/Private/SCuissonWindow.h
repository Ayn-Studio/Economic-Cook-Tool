#pragma once
#include "CoreMinimal.h"
#include "Widgets/SCompoundWidget.h"
#include "Widgets/Input/SEditableTextBox.h"
#include "Widgets/Input/SMultiLineEditableTextBox.h"
#include "HAL/PlatformProcess.h"

/** Fenêtre « Cuisson ciblée des maps » : écrit une config JSON puis lance outils/cuisson_map.py en processus séparé. */
class SCuissonWindow : public SCompoundWidget
{
public:
	SLATE_BEGIN_ARGS(SCuissonWindow) {}
		SLATE_ARGUMENT(FString, RacinePlugin)
	SLATE_END_ARGS()

	void Construct(const FArguments& InArgs);
	/** Fenêtre ouverte (pour les commandes console EconomicCook.Analyser / EconomicCook.Cuire). */
	static TSharedPtr<SCuissonWindow> Actif();
	void LancerDepuisConsole(const FString& Action) { OnLancer(Action); }
	/** Capture Slate de cette fenêtre seule (indépendante de ce qui la recouvre à l'écran), PNG. */
	bool CapturerDansFichier(const FString& Chemin);
	virtual ~SCuissonWindow() override;
	virtual void Tick(const FGeometry& AllottedGeometry, const double InCurrentTime, const float InDeltaTime) override;

private:
	FString RacinePlugin;
	TSharedPtr<SEditableTextBox> TxtProjet, TxtMoteurInclus, TxtTravail, TxtSortie, TxtNomPack, TxtDossiers, TxtLua, TxtPacksAssets, TxtAncienPack, TxtReference, TxtEnLigne, TxtCopie;
	TSharedPtr<SMultiLineEditableTextBox> TxtCartes, TxtListeBlanche, TxtJournal;
	bool bPlugin = true;
	bool bSansDdcMateriaux = false;
	bool bSuperposer = false;

	FProcHandle Proc;
	void* PipeRead = nullptr;
	void* PipeWrite = nullptr;
	FString Journal;

	FReply OnAjouterCarteOuverte();
	FReply OnAjouterSelection();
	FReply OnLancer(const FString& Action);
	FReply OnArreter();
	FString EcrireConfig() const;
	FString Python() const;
	static TArray<FString> Lignes(const TSharedPtr<SMultiLineEditableTextBox>& T);
	TSharedRef<SWidget> Ligne(const FString& Titre, const TSharedPtr<SEditableTextBox>& T, const FString& Aide);
	void AjouterLigne(const TSharedPtr<SMultiLineEditableTextBox>& T, const FString& L);
	void AjouterJournal(const FString& S);
	void ChargerDerniereConfig();
	void SauverJournal() const;
};
