#include <iostream>
using namespace std;
int main(){
    int n;
    cin>>n;
    int a[5000000];
    for(int i=0;i<=n;i++){
        a[i]=i;
    }
    for(int i=1;i<=n;i++){
        for(int j=1;j<=i;j++){
            cout<<"*";
        }
        cout<<endl;
    }
    return 0;
}
