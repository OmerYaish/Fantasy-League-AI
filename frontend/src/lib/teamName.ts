export const MAX_TEAM_NAME = 30;

export function savedTeamName(value: string | null | undefined): string | null {
  const name = value?.trim();
  return name && name !== "קבוצה ללא שם" ? name : null;
}

export function teamNameError(value: string): string | null {
  if (/[\p{Cc}\p{Cf}]/u.test(value)) return "שם הקבוצה אינו יכול להכיל תווי בקרה.";
  const name = savedTeamName(value);
  if (!name) return "יש לבחור שם לקבוצה לפני השמירה.";
  if (Array.from(name).length > MAX_TEAM_NAME) return "שם הקבוצה יכול להכיל עד 30 תווים.";
  return null;
}
