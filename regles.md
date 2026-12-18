# Règles de la stratégie de placement

Version simplifiée du 3 décembre 2026, décidée par Daniel (remplace la version
du 21 novembre 2026 ; l'ancienne reste dans l'historique Git). Document de
référence des analyses de Claude. Il ne se modifie qu'à une revue mensuelle,
avec l'accord de Daniel. Les valeurs chiffrées sont dans **cibles.txt**, lu
aussi par la page « Mes valeurs ». Modifié le 18 décembre 2026 avec l'accord
de Daniel (§5 : pas de vente sous le prix d'achat sur le seul classement ;
cas d'invalidation des lignes anciennes et règle de prix d'Airbus).

## 1. Principes

- Horizon : retraite vers 2042. Pas de besoin de revenu.
- Versement d'environ **1 000 € par mois, le premier vendredi du mois qui
  n'est pas férié** (si ce vendredi est férié en France ou si la Bourse de
  Paris est fermée, le vendredi suivant).
- Toute décision applique une règle écrite ici et laisse une trace dans
  notes/.

## 2. Répartition : 65 % actions, 35 % défensif

- Sur tout le patrimoine : PEG, PEA, assurance vie et livrets. Le défensif,
  ce sont le fonds euros, le monétaire, les livrets et la part obligataire
  du Label Équilibre (50 % du fonds, comme dans supports.txt).
- Si l'écart dépasse **5 points**, on corrige d'abord par les versements,
  puis par un arbitrage s'il le faut.
- C'est la seule règle de répartition : pas de palier de baisse, pas de
  pari sur les marchés.

## 3. La poche actions

- **Cœur : MSCI World** (WPEA dans le PEA, Actions Internationales dans le
  PEG).
- **Europe : 30 % de la poche actions**, toutes sources confondues (la part
  européenne du MSCI World, le Label Équilibre, les actions européennes et
  l'ETF MSCI Europe PCEU), atteinte par les versements sur PCEU.
- **Émergents : 10 % de la poche actions**, via PAASI (Asie émergente).
- **Bonnes affaires : 10 % au plus de la poche actions** (§5).

## 4. Le versement du mois

- **350 € dans l'assurance vie** : au moins 30 % sur Amundi Euro Liquidity
  (condition du bonus du fonds euros), le reste sur le fonds euros ; plus de
  monétaire si le contrat est sous 32 % d'unités de compte (§6).
- **650 € d'actions, en un seul ordre**, sur le support le plus en retard,
  en euros, sur sa cible : PCEU si l'Europe est sous 30 %, PAASI si les
  émergents sont sous 10 % ; si les deux sont à leur cible, WPEA.
- Un mois où une bonne affaire est achetée (§5), les 650 € vont à l'action ;
  si l'achat dépasse 650 €, le complément est pris sur les 350 € du
  défensif.

## 5. La poche « bonnes affaires »

### Ce qu'on cherche

Une entreprise **solide, bon marché, dont le cours ne s'effondre pas**.
Acheter une action seulement parce qu'elle a beaucoup baissé va contre les
études : à 3-12 mois, les titres en forte baisse ont tendance à continuer de
baisser. On combine donc trois familles de signaux parmi les mieux
documentées, en Europe comme ailleurs :

- **Valeur** : bénéfices attendus et flux de trésorerie disponible élevés
  par rapport au prix ;
- **Qualité** : rentabilité, marge, peu de dette, et le score de Piotroski
  (9 tests comptables d'une année sur l'autre). Parmi les actions bon
  marché, il sépare celles qui se redressent de celles qui restent des
  pièges ;
- **Tendance** : performance sur 12 mois hors dernier mois. Une action bon
  marché qui continue de chuter est souvent un piège.

### Le tri automatique (script bonnes_affaires.py, chaque soir de bourse)

- Univers : les valeurs éligibles au PEA suivies par telemesure-zone-euro.
- Filtres éliminatoires : banques, assurances et foncières exclues ;
  capitalisation d'au moins 1 milliard ; dette nette / EBITDA sous 2,5 ;
  flux de trésorerie disponible positif ; marge d'exploitation et
  rentabilité des capitaux propres au-dessus de 10 % ; Piotroski d'au moins
  6 sur 9 ; tendance hors des 30 % les plus faibles.
- Score : moyenne des rangs valeur, qualité et tendance. Le résultat, les
  dix meilleures candidates, est dans rapports/bonnes-affaires.md.

### La vérification par Claude (note du soir)

Pour les meilleures candidates, par recherche web :
1. y a-t-il une mauvaise nouvelle propre à l'entreprise depuis moins de deux
   mois (avertissement, objectifs réduits) ? Si oui, on attend ;
2. les analystes baissent-ils encore leurs prévisions de bénéfices ? Si
   oui, on attend ;
3. date des prochains résultats ; achats de dirigeants (déclarations AMF) ;
   rachats d'actions ; PER face à sa médiane sur 5 ans.

Avis net : acheter, attendre (catalyseur et date), éviter. Chaque avis est
noté dans suivi/journal-avis.csv.

### Achat, durée, sortie

- **Au plus un achat par mois**, le jour du versement, entre 500 et 1 000 € :
  la meilleure candidate avec un avis « acheter ». Une ligne : **5 % du
  patrimoine au plus**.
- **Revue de chaque ligne 12 mois après l'achat** : on garde si elle passe
  toujours les filtres et reste dans la moitié haute du classement ; sinon on
  vend (sans impôt dans le PEA) et l'argent revient au versement suivant.
- **Sous le prix d'achat, pas de vente sur le seul classement** (ajout du
  18 décembre 2026) : si la ligne passe toujours tous les filtres mais est
  sortie de la moitié haute du classement alors que son cours est sous son
  prix d'achat, on la garde et on refait la revue 6 mois plus tard, avec les
  mêmes règles.
- Vente avant 12 mois seulement si la société ne passe plus les filtres de
  dette ou de flux de trésorerie, ou si son Piotroski tombe à 3 ou moins.
  Ces ventes sur alerte de fond, comme celles d'une ligne qui ne passe plus
  les filtres à la revue, s'appliquent même sous le prix d'achat.
- Lignes déjà détenues avant cette stratégie : elles suivent leur thèse. On
  sort si elle est invalidée par un fait sur l'entreprise, jamais sur une
  simple variation de cours, sauf la règle de prix d'Airbus. Thèses et cas
  d'invalidation (18 décembre 2026) :
  - **ASML** (PEA) : conviction, monopole de la lithographie EUV. Invalidée
    si un concurrent livre une machine EUV qui fonctionne en production, ou
    si une interdiction durable lui ferme un marché majeur et casse sa
    croissance sur plusieurs années.
  - **Air Liquide** (PEA) : valeur de fond, croissance régulière. Invalidée
    par une baisse durable des marges, un endettement qui dérape après une
    grosse acquisition, ou la perte de sa régularité de croissance sur
    plusieurs années.
  - **Genfit** (PEA) : seule ligne spéculative, pas de renforcement.
    Invalidée par l'échec de l'essai clinique principal, l'abandon du
    programme qui porte la valeur, ou une trésorerie épuisée avec une
    augmentation de capital très diluante.
  - **Airbus** (PEG, actionnariat salarié) : règle de prix, par exception.
    Dès que le cours de clôture atteint **224,76 €** (prix d'achat de
    204,33 € + 10 %), toute la ligne bascule vers Actions Internationales
    ESR dans le PEG (basculement possible à tout moment).

### Contrôle

- **Témoin** : chaque achat est comparé au même montant placé sur WPEA le
  même jour. Si la poche fait plus de 10 points de moins que WPEA sur 3 ans,
  on la ferme et l'argent revient au MSCI World.
- **Journal des avis** : à chaque revue mensuelle, performance de chaque avis
  face au MSCI World. Aucune conclusion avant 12 mois.

## 6. Assurance vie

- Bonus de 1,5 % sur le fonds euros : chaque versement contient au moins
  30 % d'unités de compte, et le contrat doit en compter plus de 30 % au
  31 décembre. Zone visée : **32 à 35 %**.
- Unités de compte : monétaire uniquement (Amundi Euro Liquidity).
- Revue de décembre : vérifier la part prévue au 31 décembre ; sous 31 %,
  arbitrage du fonds euros vers le monétaire avant le 20 décembre.
- Revue de février : saisir les intérêts et le bonus crédités fin janvier.

## 7. Enveloppes

- **PEA** en priorité pour les actions, jusqu'au plafond de 150 000 €.
- **PEG et PER** : seulement l'intéressement et la participation (pas
  d'abondement sur les versements volontaires).
- **Livrets** : épargne de précaution, comptée dans le défensif.

## 8. Qui fait quoi

| Qui | Quand | Quoi |
|---|---|---|
| Script bonnes_affaires.py (GitHub) | Chaque soir de bourse | Classement des bonnes affaires dans rapports/bonnes-affaires.md |
| Claude (tâche planifiée) | Chaque soir de bourse, vers 20 h 15 | Note courte dans l'application : verdict, alerte s'il faut agir, bonnes affaires vérifiées |
| Claude (tâche planifiée) | Le premier vendredi non férié, 7 h 45 | Revue mensuelle : répartition, versement, achat éventuel, témoin et journal des avis |
| Alerte de bande (Cloudflare) | Toutes les 5 minutes en séance | Message Telegram si une valeur cotée bouge de plus de 3 % dans la journée |
| Daniel | Jour du versement | Passer les ordres et les saisir dans l'onglet Saisie |
