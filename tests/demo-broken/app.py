import pandas as pd
import streamlit as st
import yaml

st.title("Student budget")

with open("config.yaml") as f:
    budget = yaml.safe_load(f)["monthly_budget"]

sales = pd.read_csv("C:/Users/me/Desktop/sales.csv")

spent = sales.groupby("category")["amount"].sum()
table = pd.DataFrame({"Budget": pd.Series(budget), "Spent": spent}).fillna(0)
table["Left"] = table["Budget"] - table["Spent"]

st.metric("Total left this month", f"₹{table['Left'].sum():,.0f}")
st.bar_chart(table[["Budget", "Spent"]])
st.dataframe(table)
