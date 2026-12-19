import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "פרטיות | פנטזי ליגת האלופות" };

/** What the site actually stores, matching the backend (users, sessions, fantasy_teams, league collections). */
export default function PrivacyPage() {
  return (
    <article className="mx-auto w-full max-w-2xl pt-4 text-body leading-relaxed text-ink-200 sm:pt-10">
      <h1 className="page-title">פרטיות</h1>
      <p className="mt-4">
        Fantasy League AI הוא פרויקט אקדמי שמופעל לתקופה מוגבלת לצורך הערכה בלבד. האתר אינו מסחרי, אינו מציג פרסומות ואינו
        משתמש בכלי ניתוח או מעקב.
      </p>

      <h2 className="mt-8 text-lg font-bold text-snow">מה נשמר</h2>
      <ul className="mt-3 list-disc space-y-2 ps-5">
        <li>
          <strong className="text-snow">מחשבון Google:</strong> מזהה החשבון, השם, כתובת האימייל המאומתת וקישור לתמונת
          הפרופיל. אין לנו גישה לסיסמה או לשירותי Google אחרים.
        </li>
        <li>
          <strong className="text-snow">בשימוש באתר:</strong> הקבוצה ששמרתם, שם הקבוצה, הרכבי המחזורים שננעלו, הליגות
          שהצטרפתם אליהן ומועדי ההתחברות האחרונים.
        </li>
        <li>
          <strong className="text-snow">עוגיות:</strong> עוגיית התחברות (עד 30 יום) ועוגיה קצרה שמאבטחת את תהליך
          ההתחברות (עד 10 דקות). אלה עוגיות הכרחיות בלבד.
        </li>
        <li>
          <strong className="text-snow">הגנה מפני שימוש לרעה:</strong> כדי להגביל בקשות חוזרות נשמר לפרק זמן קצר מזהה
          מוצפן (hash) של כתובת ה־IP, והוא נמחק אוטומטית.
        </li>
      </ul>

      <h2 className="mt-8 text-lg font-bold text-snow">מי רואה את המידע</h2>
      <p className="mt-3">
        חברי ליגה שאתם חברים בה רואים את השם שלכם מ־Google, את שם הקבוצה, את הניקוד ואת ההרכבים לאחר נעילת כל מחזור.
        כתובת האימייל אינה מוצגת למשתמשים אחרים. המידע נשמר במסד נתונים של MongoDB Atlas והאתר מתארח ב־Vercel.
      </p>

      <h2 className="mt-8 text-lg font-bold text-snow">מחיקה</h2>
      <p className="mt-3">
        אפשר לבקש ממפעיל האתר למחוק את החשבון ואת כל המידע הקשור אליו. בתום תקופת ההערכה האתר ייסגר.
      </p>

      <p className="mt-10 border-t border-ink-700 pt-5 text-sm text-ink-300">
        <Link href="/login" className="font-semibold text-spark-hi underline-offset-4 hover:underline">
          חזרה להתחברות
        </Link>
      </p>
    </article>
  );
}
