import { LegalDocument, LegalSection } from '@/components/legal/LegalDocument';
import { analyticsId } from '@/lib/consent';

export default function Page() {
  return (
    <LegalDocument title="Cookies et stockages locaux">
      <LegalSection title="Stockages nécessaires">
        <p>Radar peut conserver les tokens de session, l’espace sélectionné et les préférences d’interface dans le navigateur, notamment dans le stockage local. Les informations nécessaires à la connexion sont supprimées lors de la déconnexion. Les préférences peuvent être effacées dans les réglages du navigateur.</p>
      </LegalSection>
      <LegalSection title="Mesure d’audience facultative">
        {analyticsId ? (
          <p>Après votre accord, Google Analytics mesure la consultation de l’accueil public et de la page des offres. Radar transmet le chemin de ces pages sans les paramètres d’URL. Google peut traiter des données pseudonymes. Ce choix n’active pas la publicité personnalisée.</p>
        ) : (
          <p>La mesure d’audience facultative est désactivée sur cette installation.</p>
        )}
      </LegalSection>
      {analyticsId && (
        <LegalSection title="Durées et retrait">
          <p>Radar conserve l’acceptation ou le refus pendant six mois calendaires, avec la date et la version de la notice. La durée des cookies Google Analytics est limitée à 180 jours sans renouvellement à chaque visite. La durée des données chez Google se règle séparément.</p>
          <p>Vous pouvez retirer votre accord via « Préférences cookies ». Le retrait désactive la mesure et supprime les cookies Google Analytics accessibles à ce domaine. Le choix est partagé entre les onglets Radar du même navigateur lorsque le stockage local est disponible.</p>
        </LegalSection>
      )}
    </LegalDocument>
  );
}
